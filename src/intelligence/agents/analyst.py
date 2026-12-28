"""Agente analista: consulta la base de ventas, calcula métricas y redacta la respuesta final."""
from langchain_core.runnables import RunnableConfig

from intelligence.agents.common import history_text, run_tool_agent
from intelligence.state import AgentState

SYSTEM = (
    "Eres un analista de datos que redacta la respuesta final en español. Si la pregunta requiere cifras, "
    "obtenlas con query_sales_db (tabla ventas: region, producto, anio, unidades, ingresos) y compute_stats; "
    "nunca inventes números. Usa las notas de investigación y cita sus fuentes tal cual "
    "([Fuente: archivo#chunk]). La respuesta debe incluir cifras concretas (si aplican) y terminar con una "
    "línea 'CONCLUSIÓN: ...' que responda la pregunta. "
    "Si recibes feedback de validación, corrige exactamente lo que pide."
)


def make_analyst_node(llm, tools):
    async def analyst_node(state: AgentState, config: RunnableConfig) -> dict:
        v = state.get("verdict")
        feedback = v["feedback"] if v and not v["approved"] and v["target"] == "analyst_agent" else ""
        hist = history_text(state.get("messages", []))
        prompt = (f"Pregunta: {state['task']}\n"
                  + (f"\nContexto previo de la conversación:\n{hist}\n" if hist else "")
                  + f"\nNotas de investigación:\n{state.get('research_notes') or '(aún no hay)'}\n"
                  + (f"\nFeedback de validación a corregir: {feedback}" if feedback else ""))
        analysis, evidence = await run_tool_agent(llm, SYSTEM, prompt, tools, config=config)
        return {"analysis": analysis, "evidence": evidence, "verdict": None}

    return analyst_node
