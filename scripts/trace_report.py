"""Convierte traces/spans-*.jsonl en un reporte Markdown con el árbol de spans,
duración, tokens y costo estimado por traza. Uso: python scripts/trace_report.py [salida.md]"""
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()
P_IN, P_OUT = float(os.getenv("PRICE_INPUT_PER_1M", "0.15")), float(os.getenv("PRICE_OUTPUT_PER_1M", "0.60"))
KEEP = ("LangGraph", "supervisor", "research_agent", "analyst_agent", "validation", "ChatOpenAI",
        "search_documents", "query_sales_db", "compute_stats", "api.", "CreateEmbeddingResponse", "Embeddings")


def load() -> list[dict]:
    spans = []
    for f in sorted(Path("traces").glob("spans-*.jsonl")):
        spans += [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]
    return spans


def main() -> None:
    spans = load()
    by_trace = defaultdict(list)
    for s in spans:
        by_trace[s["trace_id"]].append(s)
    lines = ["# Reporte de trazas\n",
             f"Spans totales: {len(spans)} · Trazas: {len(by_trace)}. Costo estimado con "
             f"${P_IN}/1M tokens de entrada y ${P_OUT}/1M de salida.\n"]
    for tid, ss in sorted(by_trace.items(), key=lambda kv: min(s["start_ns"] for s in kv[1])):
        roots = [s for s in ss if s["parent_id"] is None]
        root = min(roots, key=lambda s: s["start_ns"])
        api = next((x for x in ss if x["name"].startswith("api.ask")), None)
        if api is None:      # health checks, cache hits, etc.: sin ejecución del grafo
            continue
        children = defaultdict(list)
        for s in ss:
            children[s["parent_id"]].append(s)
        kinds = {x["span_id"]: x["attributes"].get("openinference.span.kind") for x in ss}
        outer = [x for x in ss if x["attributes"].get("openinference.span.kind") == "LLM"
                 and kinds.get(x["parent_id"]) != "LLM"]   # evita contar ChatOpenAI + ChatCompletion dos veces
        tin = sum(s["attributes"].get("llm.token_count.prompt", 0) for s in outer)
        tout = sum(s["attributes"].get("llm.token_count.completion", 0) for s in outer)
        cost = tin / 1e6 * P_IN + tout / 1e6 * P_OUT
        dur = (root["end_ns"] - root["start_ns"]) / 1e9
        sess = next((x["attributes"]["session.id"] for x in ss if "session.id" in x["attributes"]), "-")
        lines.append(f"\n## Traza `{tid[:12]}…` · sesión `{sess}`\n")
        lines.append(f"**Pregunta:** {api['attributes'].get('input.value','')}\n")
        lines.append(f"**Duración:** {dur:.1f}s · **tokens:** {tin} in / {tout} out · **costo estimado:** ${cost:.5f}\n")
        lines.append("```")

        def walk(span, depth):
            kind = span["attributes"].get("openinference.span.kind", "")
            d = (span["end_ns"] - span["start_ns"]) / 1e6
            keep = depth == 0 or kind in ("LLM", "TOOL", "EMBEDDING", "RETRIEVER") or any(span["name"].startswith(k) for k in KEEP)
            if span["name"].startswith("fastapi"):
                keep = False
            if keep and not span["name"].startswith(("RunnableSequence", "ChannelWrite", "_route", "route_from")):
                tok = ""
                if kind == "LLM":
                    tok = f"  [{span['attributes'].get('llm.token_count.prompt',0)}→{span['attributes'].get('llm.token_count.completion',0)} tok]"
                lines.append(f"{'  '*depth}{span['name']} ({kind or 'span'}) {d:.0f}ms{tok}")
                depth += 1
            for c in sorted(children.get(span["span_id"], []), key=lambda x: x["start_ns"]):
                walk(c, depth)

        walk(root, 0)
        lines.append("```")
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "docs/evidence/trace-report.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    print("reporte:", out)


main()
