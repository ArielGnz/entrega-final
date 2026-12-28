"""API FastAPI: contratos Pydantic, auth opcional, rate limit, cache (Redis), SSE."""
import hashlib
import json
import logging
import secrets
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
import openai

from intelligence import __version__, service
from intelligence.cache import create_cache, question_key
from intelligence.config import Settings, get_settings
from intelligence.db import init_sales_db
from intelligence.graph import build_graph
from intelligence.llm import make_llm
from intelligence.observability import setup_tracing, shutdown_tracing
from intelligence.rag import HybridRetriever
from intelligence.schemas import AskRequest, AskResponse, HealthResponse, ThreadHistory
from intelligence.tools import Deps

log = logging.getLogger("intelligence")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    setup_tracing(settings)
    await init_sales_db(settings.sales_db_path)
    retriever = await HybridRetriever.create(settings)
    settings.checkpoint_db_path.parent.mkdir(parents=True, exist_ok=True)
    app.state.settings = settings
    app.state.cache = await create_cache(settings)
    # El checkpointer async persiste el estado de cada thread en SQLite (sobrevive a reinicios).
    async with AsyncSqliteSaver.from_conn_string(str(settings.checkpoint_db_path)) as saver:
        app.state.graph = build_graph(Deps(settings, retriever), make_llm(settings), saver)
        app.state.chunks = len(retriever.chunks)
        log.info("Sistema listo: %d chunks, cache=%s", len(retriever.chunks), app.state.cache.backend)
        yield
    await retriever.close()
    await app.state.cache.close()
    shutdown_tracing()


app = FastAPI(
    title="Intelligence System API",
    version=__version__,
    description="RAG híbrido + agentes con Supervisor (LangGraph) + trazabilidad con Arize Phoenix.",
    lifespan=lifespan,
)


# ------------------------------------------------------------------ seguridad
async def require_api_key(request: Request, x_api_key: str | None = Header(default=None)) -> None:
    expected = request.app.state.settings.api_key.get_secret_value()
    if expected and not secrets.compare_digest(x_api_key or "", expected):
        raise HTTPException(status_code=401, detail="API key inválida o ausente (header X-API-Key)")


async def rate_limit(request: Request, x_api_key: str | None = Header(default=None)) -> None:
    s: Settings = request.app.state.settings
    who = x_api_key or (request.client.host if request.client else "anon")
    key = "rl:" + hashlib.sha256(who.encode()).hexdigest()[:16]
    if await request.app.state.cache.hit(key, 60) > s.rate_limit_per_minute:
        raise HTTPException(status_code=429, detail="Demasiadas solicitudes, intenta en un minuto",
                            headers={"Retry-After": "60"})


protected = [Depends(require_api_key), Depends(rate_limit)]


# ------------------------------------------------------------------ errores
@app.exception_handler(openai.APIError)
async def openai_error_handler(_: Request, exc: openai.APIError):
    log.error("Error del proveedor LLM: %s", exc)
    return JSONResponse(status_code=502, content={"detail": f"Error del proveedor LLM: {type(exc).__name__}"})


# ---------------------------------------------------------------- endpoints
@app.get("/health", response_model=HealthResponse, tags=["ops"])
async def health(request: Request) -> HealthResponse:
    checks = {"graph": "ok", "index": f"{request.app.state.chunks} chunks",
              "cache": request.app.state.cache.backend}
    return HealthResponse(status="ok", version=__version__, checks=checks)


@app.post("/v1/ask", response_model=AskResponse, dependencies=protected, tags=["agent"],
          summary="Resuelve una tarea compleja (RAG + agentes)")
async def ask(body: AskRequest, request: Request) -> AskResponse:
    cache, ttl = request.app.state.cache, request.app.state.settings.cache_ttl_seconds
    # Solo las preguntas SIN thread_id (sin memoria) son cacheables.
    ckey = question_key(body.question) if body.thread_id is None else None
    if ckey and (hit := await cache.get(ckey)):
        res = AskResponse.model_validate_json(hit)
        return res.model_copy(update={"cached": True, "latency_ms": 0})
    res = await service.ask(request.app.state.graph, body.question, body.thread_id)
    if ckey and res.approved:
        await cache.set(ckey, res.model_dump_json(), ttl)
    return res


@app.post("/v1/ask/stream", dependencies=protected, tags=["agent"],
          summary="Igual que /v1/ask pero emite Server-Sent Events por cada paso del grafo")
async def ask_stream(body: AskRequest, request: Request):
    async def gen():
        try:
            async for ev in service.ask_stream(request.app.state.graph, body.question, body.thread_id):
                yield f"event: {ev['event']}\ndata: {json.dumps(ev, ensure_ascii=False, default=str)}\n\n"
        except openai.APIError as e:
            yield f"event: error\ndata: {json.dumps({'detail': type(e).__name__})}\n\n"
    return StreamingResponse(gen(), media_type="text/event-stream")


@app.get("/v1/threads/{thread_id}", response_model=ThreadHistory, dependencies=protected, tags=["agent"],
         summary="Historial persistido (checkpointer) de una conversación")
async def thread(thread_id: str, request: Request) -> ThreadHistory:
    h = await service.history(request.app.state.graph, thread_id)
    if h is None:
        raise HTTPException(status_code=404, detail="thread_id desconocido")
    return h


@app.get("/v1/graph", tags=["ops"], summary="Diagrama Mermaid del grafo de agentes")
async def graph_diagram(request: Request) -> dict:
    return {"mermaid": request.app.state.graph.get_graph().draw_mermaid()}
