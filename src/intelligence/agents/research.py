"""Agente investigador: su herramienta es el RAG híbrido."""
from langchain_core.runnables import RunnableConfig

from intelligence.agents.common import history_text, run_tool_agent
from intelligence.state import AgentState

SYSTEM = (
    "Eres un investigador. Usa SIEMPRE search_documents para obtener hechos de la base documental "
    "(puedes llamarla varias veces y filtrar con category='market' o 'fastapi'). "
    "Devuelve una lista de hechos relevantes en español; CADA hecho debe terminar con su fuente "
    "exactamente como la entrega la herramienta, p. ej. [Fuente: cors.md#2]. No inventes hechos "
    "que no estén en los resultados. Si recibes feedback de validación, corrige exactamente lo que pide."
)


def make_research_node(llm, tools):
    async def research_node(state: AgentState, config: RunnableConfig) -> dict:
        v = state.get("verdict")
        feedback = v["feedback"] if v and not v["approved"] and v["target"] == "research_agent" else ""
        hist = history_text(state.get("messages", []))
        prompt = (f"Tarea: {state['task']}\n"
                  + (f"\nContexto previo de la conversación:\n{hist}\n" if hist else "")
                  + (f"\nFeedback de validación a corregir: {feedback}" if feedback else ""))
        notes, _ = await run_tool_agent(llm, SYSTEM, prompt, tools, config=config)
        # las notas cambiaron: el análisis previo (si existía) ya no es válido
        return {"research_notes": notes, "analysis": "", "evidence": "", "verdict": None}

    return research_node
