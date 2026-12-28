"""Tests del grafo y la API con un LLM falso y un retriever falso (offline, deterministas):
verifican el ruteo del Supervisor, el ciclo de rechazo -> corrección y la persistencia del checkpointer."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from intelligence import service
from intelligence.config import Settings
from intelligence.graph import build_graph
from intelligence.schemas import SearchDocsOutput, SupervisorDecision, ValidationVerdict
from intelligence.state import new_turn_input
from intelligence.tools import Deps


class ScriptedLLM:
    """LLM mínimo: texto fijo para los agentes; structured_output según el 'rol' pedido."""

    def __init__(self, verdicts):
        self.verdicts = list(verdicts)
        self.calls = 0

    def bind_tools(self, tools):
        return self

    async def ainvoke(self, msgs, config=None):
        self.calls += 1
        return AIMessage(content="Hecho X [Fuente: a.md#0]. Hecho Y [Fuente: b.md#1]. CONCLUSIÓN: 42")

    def with_structured_output(self, schema):
        outer = self

        class _S:
            async def ainvoke(self, msgs, config=None):
                if schema is SupervisorDecision:
                    return SupervisorDecision(next="research_agent", reason="empezar")
                return outer.verdicts.pop(0)
        return _S()


def _deps(tmp_path):
    s = Settings(sales_db_path=tmp_path / "v.sqlite", checkpoint_db_path=tmp_path / "c.sqlite")
    return Deps(s, retriever=SimpleNamespace(search=None))


async def test_reject_then_approve_cycle_and_persistence(tmp_path):
    llm = ScriptedLLM([
        ValidationVerdict(approved=False, target="research_agent", feedback="faltan fuentes"),
        ValidationVerdict(approved=True, target=None, feedback="ok"),
    ])
    async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "c.sqlite")) as saver:
        g = build_graph(_deps(tmp_path), llm, saver)
        res = await service.ask(g, "pregunta de prueba", "t1")
        assert res.approved and res.revisions == 1
        # research -> analyst -> validation(rechaza) -> research -> analyst -> validation(aprueba) -> END
        assert res.route == ["research_agent", "analyst_agent", "validation",
                             "research_agent", "analyst_agent", "validation", "END"]
        assert res.sources == ["a.md#0", "b.md#1"]
        # 2do turno en el mismo thread: la memoria se conserva y el trabajo del turno se reinicia
        llm.verdicts.append(ValidationVerdict(approved=True, target=None, feedback="ok"))
        res2 = await service.ask(g, "segunda pregunta", "t1")
        assert res2.route[0] == "research_agent"
        h = await service.history(g, "t1")
        assert [m.role for m in h.messages] == ["user", "assistant", "user", "assistant"]

    # "reinicio del servidor": nuevo saver sobre el mismo archivo -> la conversación sigue ahí
    async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "c.sqlite")) as saver2:
        g2 = build_graph(_deps(tmp_path), llm, saver2)
        h2 = await service.history(g2, "t1")
        assert len(h2.messages) == 4
        assert await service.history(g2, "no-existe") is None


async def test_retries_exhausted_delivers_with_warning(tmp_path):
    reject = ValidationVerdict(approved=False, target="analyst_agent", feedback="mal")
    llm = ScriptedLLM([reject] * 10)
    async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "c.sqlite")) as saver:
        g = build_graph(_deps(tmp_path), llm, saver)
        res = await service.ask(g, "pregunta imposible", "t2")
    assert not res.approved and "sin aprobación" in res.answer
    assert res.revisions == 3  # max_revisions(2) + 1 -> corta el bucle


def test_api_validation_auth_and_errors(monkeypatch, tmp_path):
    monkeypatch.setenv("API_KEY", "secreto")
    monkeypatch.setenv("SALES_DB_PATH", str(tmp_path / "v.sqlite"))
    monkeypatch.setenv("CHECKPOINT_DB_PATH", str(tmp_path / "c.sqlite"))
    monkeypatch.setenv("INDEX_DIR", str(tmp_path / "idx"))
    from intelligence.config import get_settings
    get_settings.cache_clear()

    from intelligence.api import main as api
    from intelligence.rag import HybridRetriever

    async def fake_create(settings):
        import numpy as np
        from intelligence.rag.chunking import Chunk
        from intelligence.rag.dense import LocalDense
        ch = [Chunk("a.md", "market", 0, "texto")]
        return HybridRetriever(settings, ch, LocalDense(ch, np.ones((1, 2), dtype="float32")), None)

    monkeypatch.setattr(api.HybridRetriever, "create", fake_create)
    monkeypatch.setattr(api, "setup_tracing", lambda s: None)
    monkeypatch.setattr(api, "shutdown_tracing", lambda: None)

    with TestClient(api.app) as c:
        assert c.get("/health").json()["status"] == "ok"
        assert c.post("/v1/ask", json={"question": "hola mundo"}).status_code == 401
        h = {"X-API-Key": "secreto"}
        assert c.post("/v1/ask", json={"question": "x"}, headers=h).status_code == 422
        assert c.post("/v1/ask", json={"question": "hola mundo", "extra": 1}, headers=h).status_code == 422
        assert c.get("/v1/threads/nada", headers=h).status_code == 404
        assert "supervisor" in c.get("/v1/graph").json()["mermaid"]
    get_settings.cache_clear()
