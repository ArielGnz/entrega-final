"""Exporta el diagrama Mermaid del grafo (sin llamar al LLM) a docs/graph.mmd."""
from pathlib import Path

from langchain_openai import ChatOpenAI

from intelligence.config import get_settings
from intelligence.graph import build_graph
from intelligence.tools import Deps

s = get_settings()
g = build_graph(Deps(s, retriever=None), ChatOpenAI(model=s.llm_model, api_key="x"))  # type: ignore[arg-type]
Path("docs").mkdir(exist_ok=True)
Path("docs/graph.mmd").write_text(g.get_graph().draw_mermaid(), encoding="utf-8")
print(g.get_graph().draw_mermaid())
