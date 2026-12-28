# Intelligence System

Sistema de IA de grado de producción que resuelve preguntas complejas combinando **conocimiento específico (RAG híbrido sobre Pinecone)**, **razonamiento multi-paso (agentes coordinados por un Supervisor en LangGraph)**, una **API FastAPI documentada** y **trazabilidad completa** (OpenTelemetry → Arize Phoenix).

> **Si tuvieras 5 minutos con un ingeniero senior:** un `Supervisor` (LLM + reglas duras) delega en un `research_agent` (cuya herramienta es un RAG híbrido BM25 + embeddings fusionado con RRF), en un `analyst_agent` (SQL de solo lectura + estadísticas) y en un nodo `validation` que audita el resultado con una rúbrica y *devuelve el trabajo al responsable* si falla. Todo es `async` de punta a punta, cada frontera está validada con Pydantic, el estado de cada conversación persiste en un Checkpointer de LangGraph (SQLite async) y cada ejecución deja un árbol de spans con tokens y costo.

## Arranque con un solo comando

```bash
cp .env.example .env        # completar OPENAI_API_KEY (y PINECONE_API_KEY, opcional)
docker compose up --build   # API + Redis + Phoenix      (o:  ./run.sh   |   .\run.ps1 en Windows)
```

| Servicio | URL |
|---|---|
| API + Swagger | http://localhost:8000/docs |
| Arize Phoenix (trazas) | http://localhost:6006 |

`run.sh` / `run.ps1` usan Docker si está disponible y, si no, crean un venv local (Python ≥ 3.12) y levantan solo la API. Sin `PINECONE_API_KEY` el índice vectorial es local (numpy en disco); sin Redis, la caché y el rate-limit degradan a memoria; sin Phoenix, los spans igual se escriben en `traces/*.jsonl`.

### Probarlo

```bash
curl -X POST localhost:8000/v1/ask -H 'content-type: application/json' \
  -d '{"question":"¿Qué región vendió más en 2024 y qué tendencia de mercado lo respalda?","thread_id":"demo-1"}'
curl localhost:8000/v1/threads/demo-1        # historial persistido por el checkpointer
```

| Endpoint | Descripción |
|---|---|
| `POST /v1/ask` | Resuelve la tarea. Devuelve respuesta, ruta de nodos, fuentes, tokens, latencia y si Validation aprobó. |
| `POST /v1/ask/stream` | Igual, por Server-Sent Events (un evento por nodo del grafo). |
| `GET /v1/threads/{id}` | Historial de la conversación (sobrevive a reinicios). |
| `GET /v1/graph` · `GET /health` | Diagrama Mermaid · estado. |

Auth opcional con `API_KEY` (header `X-API-Key`), rate limit por minuto y caché de respuestas (solo preguntas sin `thread_id`, para no saltarse la memoria).

## Arquitectura

```mermaid
flowchart TD
    C([Cliente]) -->|POST /v1/ask · Pydantic| API[FastAPI<br/>auth · rate limit · caché Redis]
    API --> G

    subgraph G[Grafo LangGraph · Checkpointer AsyncSqliteSaver]
        S{{supervisor}}
        R[research_agent<br/>tool: search_documents]
        A[analyst_agent<br/>tools: query_sales_db · compute_stats]
        V[validation<br/>rúbrica + evidencia de tools]
        S -->|delega| R
        S -->|delega| A
        S -->|audita| V
        R --> S
        A --> S
        V -->|rechazo → feedback al responsable| S
        S -->|aprobado / reintentos agotados| E([END])
    end

    R -.-> RAG[(RAG híbrido<br/>BM25 + Pinecone · RRF)]
    A -.-> DB[(SQLite ventas<br/>aiosqlite · solo lectura)]
    G -.->|OTLP · spans| PH[Arize Phoenix]
    G -.->|spans JSONL| T[traces/]
```

El diagrama generado por LangGraph está en [docs/graph.mmd](docs/graph.mmd) (`python scripts/export_graph.py`).

### Estructura

```
src/intelligence/
  config.py          Settings (pydantic-settings): TODO sale de variables de entorno
  schemas.py         Contratos Pydantic: API, entradas/salidas de tools, veredictos
  api/main.py        FastAPI (lifespan, auth, rate limit, caché, SSE, handlers de error)
  service.py         Ejecuta el grafo y arma AskResponse (reutilizable fuera de HTTP)
  graph.py           StateGraph hub-and-spoke
  state.py           AgentState persistido por el checkpointer
  agents/            supervisor · research · analyst · validation
  tools.py           Tools async con args_schema Pydantic
  rag/               chunking · BM25 · backend denso (Pinecone/local) · RRF
  db.py              aiosqlite + guard de SQL de solo lectura
  cache.py           Redis async con fallback en memoria
  observability.py   OpenTelemetry + OpenInference (LangChain, OpenAI) → Phoenix + JSONL
scripts/             run_evidence.py · trace_report.py · export_graph.py
tests/               15 tests offline (LLM falso)
docs/evidence/       Resultados de las 6 pruebas, reporte de trazas y capturas de Phoenix
```

## Decisiones de arquitectura

1. **Supervisor = LLM acotado por reglas duras.** El LLM elige solo entre las rutas que `allowed_routes()` permite según el estado. Cuando hay una única opción válida no se gasta una llamada al LLM. Garantías no negociables: no se termina sin aprobación salvo reintentos agotados (`MAX_REVISIONS`) o tope de pasos (`MAX_SUPERVISOR_STEPS`), así que no hay bucles infinitos; si se entrega sin aprobar, la respuesta lo advierte.
2. **Validation audita contra evidencia, no contra texto.** El analista guarda el log real de sus herramientas (`state.evidence`) y el validador contrasta cada cifra con él. *Aprendizaje documentado:* la primera versión solo veía el texto del analista y rechazaba cifras correctas de la base por considerarlas "inventadas" (3 rechazos y entrega sin aprobar en una pregunta trivial). Con la evidencia visible, las 6 pruebas se aprobaron.
3. **Rúbrica en un solo lugar** (`rubric.py`) usada por Supervisor y Validation, y calibrada para no exigir "2 fuentes" en preguntas puramente numéricas.
4. **RAG híbrido con RRF.** BM25 captura términos exactos (`CORS`, nombres de región), los embeddings capturan paráfrasis; se fusionan por rango (Reciprocal Rank Fusion, k=60) sin tener que calibrar escalas de score distintas. Metadato `category` (`market`/`fastapi`) filtrable en Pinecone y en BM25; el agente decide cuándo filtrar.
5. **Pinecone serverless con IDs deterministas** (`archivo#chunk`) y huella del corpus: reiniciar no re-embebe ni duplica; si cambia un `.md` se re-ingesta solo.
6. **Async real.** Solo hay `ainvoke`/`astream`, `AsyncOpenAI` (vía langchain-openai), `PineconeAsyncio`, `aiosqlite`, `redis.asyncio` y `AsyncSqliteSaver`. El único trabajo CPU (BM25, hash del corpus) corre en `asyncio.to_thread`. No hay `requests` en el proyecto.
7. **Memoria por turno limpia.** El checkpointer conserva `messages` (pregunta/respuesta); los campos de trabajo (`research_notes`, `analysis`, `verdict`, contadores…) se reinician en cada turno (`new_turn_input`). Las respuestas siguientes ven el contexto previo.
8. **Pydantic en cada frontera:** request/response de la API (`extra="forbid"`, límites, patrón de `thread_id`), entrada y salida de cada tool, y salidas estructuradas del LLM (decisión del supervisor, veredicto). Un error de validación en una tool vuelve al modelo como `ToolMessage` para que se corrija.
9. **SQL de solo lectura en dos capas:** guard de sentencia única `SELECT` + conexión SQLite `mode=ro`.
10. **Resiliencia degradada, no caída:** sin Redis → memoria; sin Phoenix → JSONL local; sin Pinecone → índice local; errores del proveedor LLM → 502 (no 500).

## Trazabilidad

`observability.py` instrumenta LangChain/LangGraph y el SDK de OpenAI con OpenInference. Cada petición genera un árbol: `POST /v1/ask → api.ask → supervisor → research_agent → ChatOpenAI → search_documents → CreateEmbeddings → … → validation`, con tokens y costo por LLM. El `thread_id` se propaga como `session.id`, por lo que Phoenix agrupa las conversaciones en *Sessions*.

**Evidencia** (6 ejecuciones completas contra la API real, todas aprobadas por Validation):

| # | Escenario | Ruta del grafo |
|---|---|---|
| 1 | Mercado + datos | research → analyst → validation |
| 2 | Documentación técnica (CORS en FastAPI) | research → analyst → validation |
| 3 | Solo datos (crecimiento de laptops) | analyst → research → analyst → validation |
| 4–5 | Multi-turno (misma `thread_id`, memoria) | ver [resultados](docs/evidence) |
| 6 | Logística (Sur vs. resto) | research → analyst → validation |

- Capturas de Phoenix: [lista de trazas](docs/evidence/screenshots/01-phoenix-lista-de-trazas.png) · [árbol de spans 1](docs/evidence/screenshots/02-phoenix-arbol-de-spans-traza-1.png) · [3](docs/evidence/screenshots/03-phoenix-arbol-de-spans-traza-3.png) · [5](docs/evidence/screenshots/04-phoenix-arbol-de-spans-traza-5.png)
- Árbol de spans, tokens y costo estimado por traza en texto: [docs/evidence/trace-report.md](docs/evidence/trace-report.md)
- Respuestas completas: `docs/evidence/resultados-*.json`

Reproducir: `python scripts/run_evidence.py` (con la API arriba) y `python scripts/trace_report.py`.
Costo típico observado con `gpt-4o-mini`: ≈ 3–7 mil tokens y ≈ US$0,001 por pregunta, 12–20 s de latencia (4–7 llamadas al LLM).

## Desarrollo

```bash
python -m venv .venv && source .venv/bin/activate      # Python >= 3.12
pip install -e ".[dev]"
pytest                                                  # 15 tests offline, sin llamar a OpenAI
```

Los tests cubren: reglas del supervisor, RRF, chunking, guard de SQL, contratos Pydantic, filtro por metadato, ciclo *rechazo → corrección → aprobación*, tope de reintentos, **persistencia del checkpointer entre "reinicios"**, auth/422/404 de la API y la caché.

## Variables de entorno

Ver [.env.example](.env.example). Nada sensible ni ningún nombre de modelo/índice está en el código; `.env` está en `.gitignore`.

## Limitaciones conocidas

- Los datos de `ventas` y los informes de `data/docs/market/` son **ficticios** (demo); el corpus `fastapi/` es documentación real de la entrega 4.
- `docker-compose.yml` y el `Dockerfile` están escritos pero **no se probaron en la máquina de desarrollo** (no tenía Docker); lo verificado fue el mismo flujo ejecutando la API y Phoenix directamente con Python. Redis tampoco se probó contra un servidor real (sí el fallback en memoria).
- Costo mostrado en los reportes locales = estimación con los precios de `.env` (`PRICE_*`); Phoenix calcula el suyo por modelo.
- El LLM-juez puede ser inconsistente: por eso el supervisor tiene reintentos acotados en vez de bucles abiertos.
