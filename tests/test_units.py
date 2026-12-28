"""Tests unitarios offline (no llaman a OpenAI)."""
import pytest
from pydantic import ValidationError

from intelligence.cache import MemoryCache
from intelligence.config import Settings
from intelligence.agents.supervisor import allowed_routes
from intelligence.db import init_sales_db, run_select, validate_select
from intelligence.rag.chunking import split_text
from intelligence.rag.retriever import rrf_fuse
from intelligence.schemas import AskRequest, SearchDocsInput
from intelligence.tools import extract_sources


def test_rrf_prefers_docs_in_both_rankings():
    scores = rrf_fuse([[1, 2, 3], [3, 1, 4]])
    assert max(scores, key=scores.get) == 1
    assert scores[1] > scores[2] and scores[3] > scores[4]


async def test_local_dense_filters_by_category():
    import numpy as np
    from intelligence.rag.chunking import Chunk
    from intelligence.rag.dense import LocalDense
    ch = [Chunk("a.md", "market", 0, "x"), Chunk("b.md", "fastapi", 0, "y")]
    d = LocalDense(ch, np.array([[1, 0], [1, 0.1]], dtype="float32"))
    res = await d.query([1.0, 0.0], 5, "fastapi")
    assert [k for k, _ in res] == ["b.md#0"]


def test_split_text_respects_size():
    text = "\n\n".join(f"Párrafo {i} " + "x" * 300 for i in range(10))
    chunks = split_text(text, size=800, overlap=50)
    assert len(chunks) > 1 and all(len(c) <= 800 + 60 for c in chunks)


@pytest.mark.parametrize("sql", ["DROP TABLE ventas", "SELECT 1; DELETE FROM ventas", "update ventas set anio=1",
                                 "SELECT * FROM ventas; SELECT 2"])
def test_sql_guard_rejects_non_select(sql):
    assert validate_select(sql) is not None


async def test_sales_db_readonly_and_query(tmp_path):
    db = tmp_path / "v.sqlite"
    await init_sales_db(db)
    ok = await run_select(db, "SELECT SUM(ingresos) FROM ventas WHERE anio=2024 AND region='Este'")
    assert ok.error is None and ok.rows[0][0] == 600600
    bad = await run_select(db, "DELETE FROM ventas")
    assert bad.error


def test_pydantic_contracts():
    with pytest.raises(ValidationError):
        AskRequest(question="ab")
    with pytest.raises(ValidationError):
        AskRequest(question="hola mundo", thread_id="con espacios!")
    with pytest.raises(ValidationError):
        AskRequest(question="hola mundo", extra_field=1)
    with pytest.raises(ValidationError):
        SearchDocsInput(query="cors", category="otra")
    assert AskRequest(question="  ¿qué es CORS?  ").question == "¿qué es CORS?"


def test_extract_sources_dedup():
    t = "a [Fuente: cors.md#1] b [Fuente: body.md#0] c [Fuente: cors.md#1]"
    assert extract_sources(t) == ["cors.md#1", "body.md#0"]


def test_supervisor_guard_rules():
    s = Settings()
    assert set(allowed_routes({}, s)) == {"research_agent", "analyst_agent"}
    assert allowed_routes({"research_notes": "n"}, s) == ["analyst_agent"]
    assert set(allowed_routes({"analysis": "a"}, s)) == {"research_agent", "validation"}
    assert allowed_routes({"research_notes": "n", "analysis": "a"}, s) == ["validation"]
    ok = {"research_notes": "n", "analysis": "a", "verdict": {"approved": True, "target": None, "feedback": ""}}
    assert allowed_routes(ok, s) == ["END"]
    rej = {"research_notes": "n", "analysis": "a", "revisions": 1,
           "verdict": {"approved": False, "target": "research_agent", "feedback": "faltan fuentes"}}
    assert allowed_routes(rej, s) == ["research_agent"]
    assert allowed_routes({**rej, "revisions": s.max_revisions + 1}, s) == ["END"]   # reintentos agotados
    assert allowed_routes({"steps": s.max_supervisor_steps}, s) == ["END"]            # anti-bucles


async def test_memory_cache_rate_counter():
    c = MemoryCache()
    assert [await c.hit("k", 60) for _ in range(3)] == [1, 2, 3]
    await c.set("a", "b", 10)
    assert await c.get("a") == "b"
