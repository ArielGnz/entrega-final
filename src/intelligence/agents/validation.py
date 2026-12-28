"""Nodo Validation: audita notas + análisis contra la rúbrica (salida estructurada Pydantic)."""
from langchain_core.runnables import RunnableConfig

from intelligence.rubric import RUBRIC
from intelligence.schemas import ValidationVerdict
from intelligence.state import AgentState


def make_validation_node(llm):
    judge = llm.with_structured_output(ValidationVerdict)

    async def validation_node(state: AgentState, config: RunnableConfig) -> dict:
        out: ValidationVerdict = await judge.ainvoke([
            ("system", f"Eres un auditor estricto pero razonable. Aprueba SOLO si se cumple toda la rúbrica:\n{RUBRIC}\n"
                       "Si rechazas, indica en target quién debe corregir (research_agent o analyst_agent) y "
                       "en feedback qué falta, de forma accionable."),
            ("human", f"Pregunta: {state['task']}\n\nNOTAS DE INVESTIGACIÓN:\n{state.get('research_notes','')}"
                      f"\n\nEVIDENCIA DE HERRAMIENTAS DEL ANALISTA (resultados reales de la base de datos; "
                      f"una cifra que coincide con esta evidencia SÍ está respaldada):\n{state.get('evidence') or '(ninguna)'}"
                      f"\n\nANÁLISIS:\n{state.get('analysis','')}"),
        ], config=config)
        approved = out.approved
        verdict = {"approved": approved, "target": None if approved else (out.target or "analyst_agent"),
                   "feedback": out.feedback}
        update: dict = {"verdict": verdict}
        if not approved:
            update["revisions"] = state.get("revisions", 0) + 1
        return update

    return validation_node
