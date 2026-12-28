"""Capa de servicio: ejecuta el grafo y arma la respuesta tipada. Sin FastAPI aquí,
así se puede reutilizar desde scripts (evidencia) y tests."""
import time
import uuid

from langchain_core.messages import HumanMessage
from openinference.instrumentation import using_session

from intelligence.llm import UsageTracker
from intelligence.observability import get_tracer
from intelligence.schemas import AskResponse, Message, ThreadHistory
from intelligence.state import new_turn_input
from intelligence.tools import extract_sources


def _config(thread_id: str, tracker: UsageTracker) -> dict:
    return {"configurable": {"thread_id": thread_id}, "callbacks": [tracker],
            "recursion_limit": 60, "run_name": "intelligence-ask"}


async def ask(graph, question: str, thread_id: str | None) -> AskResponse:
    thread_id = thread_id or f"t-{uuid.uuid4().hex[:12]}"
    tracker, t0 = UsageTracker(), time.perf_counter()
    with using_session(thread_id), get_tracer().start_as_current_span("api.ask") as span:
        span.set_attribute("openinference.span.kind", "CHAIN")
        span.set_attribute("input.value", question)
        state = await graph.ainvoke(new_turn_input(question, HumanMessage(question)), _config(thread_id, tracker))
        span.set_attribute("output.value", state.get("final_answer", ""))
    v = state.get("verdict")
    return AskResponse(
        thread_id=thread_id, answer=state.get("final_answer", ""),
        approved=bool(v and v["approved"]), revisions=state.get("revisions", 0),
        route=state.get("route", []), sources=extract_sources(state.get("research_notes", "")),
        usage=tracker.usage, latency_ms=int((time.perf_counter() - t0) * 1000),
    )


async def ask_stream(graph, question: str, thread_id: str | None):
    """Genera eventos (dict) por cada actualización de nodo; el último es el resultado."""
    thread_id = thread_id or f"t-{uuid.uuid4().hex[:12]}"
    tracker, t0 = UsageTracker(), time.perf_counter()
    yield {"event": "start", "thread_id": thread_id}
    final: dict = {}
    with using_session(thread_id), get_tracer().start_as_current_span("api.ask_stream") as span:
        span.set_attribute("openinference.span.kind", "CHAIN")
        span.set_attribute("input.value", question)
        async for chunk in graph.astream(new_turn_input(question, HumanMessage(question)),
                                         _config(thread_id, tracker), stream_mode="updates"):
            for node, upd in chunk.items():
                final.update(upd or {})
                yield {"event": "node", "node": node, "next": (upd or {}).get("next"),
                       "verdict": (upd or {}).get("verdict")}
        span.set_attribute("output.value", final.get("final_answer", ""))
    v = final.get("verdict")
    yield {"event": "final", "result": AskResponse(
        thread_id=thread_id, answer=final.get("final_answer", ""),
        approved=bool(v and v["approved"]), revisions=final.get("revisions", 0),
        route=final.get("route", []), sources=extract_sources(final.get("research_notes", "")),
        usage=tracker.usage, latency_ms=int((time.perf_counter() - t0) * 1000)).model_dump()}


async def history(graph, thread_id: str) -> ThreadHistory | None:
    snap = await graph.aget_state({"configurable": {"thread_id": thread_id}})
    msgs = (snap.values or {}).get("messages") if snap else None
    if not msgs:
        return None
    return ThreadHistory(thread_id=thread_id, messages=[
        Message(role="user" if m.type == "human" else "assistant", content=str(m.content))
        for m in msgs if m.type in ("human", "ai")])
