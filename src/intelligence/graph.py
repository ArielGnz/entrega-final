"""Definición del grafo (StateGraph, topología hub-and-spoke con Supervisor)."""
from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from intelligence.agents import (
    make_analyst_node, make_research_node, make_supervisor_node,
    make_validation_node, route_from_supervisor,
)
from intelligence.state import AgentState
from intelligence.tools import Deps, make_analyst_tools, make_research_tools


def build_graph(deps: Deps, llm: BaseChatModel, checkpointer: BaseCheckpointSaver | None = None):
    g = StateGraph(AgentState)
    g.add_node("supervisor", make_supervisor_node(llm, deps.settings))
    g.add_node("research_agent", make_research_node(llm, make_research_tools(deps)))
    g.add_node("analyst_agent", make_analyst_node(llm, make_analyst_tools(deps)))
    g.add_node("validation", make_validation_node(llm))

    g.add_edge(START, "supervisor")
    g.add_conditional_edges(
        "supervisor", route_from_supervisor,
        {"research_agent": "research_agent", "analyst_agent": "analyst_agent",
         "validation": "validation", "END": END},
    )
    for n in ("research_agent", "analyst_agent", "validation"):
        g.add_edge(n, "supervisor")  # todos reportan de vuelta al supervisor
    return g.compile(checkpointer=checkpointer)
