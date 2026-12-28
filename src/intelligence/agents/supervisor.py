"""Supervisor: el LLM decide a quién delegar, pero SOLO dentro del conjunto de rutas
permitidas por reglas duras (anti-bucles, no terminar sin aprobación)."""
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableConfig

from intelligence.config import Settings
from intelligence.rubric import RUBRIC
from intelligence.schemas import Route, SupervisorDecision
from intelligence.state import AgentState

PROMPT = f"""Eres el Supervisor de un equipo con tres miembros:
- research_agent: busca hechos con fuente en la base documental (RAG).
- analyst_agent: consulta datos de ventas, calcula métricas y redacta la respuesta final.
- validation: audita el trabajo con la rúbrica.
Elige el siguiente paso entre las opciones permitidas que se te indican. Si hay que empezar,
prefiere research_agent salvo que la pregunta sea puramente numérica (entonces analyst_agent primero,
y luego valida directamente si no hace falta contexto documental).
Rúbrica que aplicará validation:
{RUBRIC}"""


def allowed_routes(state: AgentState, settings: Settings) -> list[Route]:
    """Reglas duras: lo único que el LLM puede elegir."""
    v = state.get("verdict")
    if state.get("steps", 0) >= settings.max_supervisor_steps:
        return ["END"]
    has_notes, has_analysis = bool(state.get("research_notes")), bool(state.get("analysis"))
    if v is not None:
        if v["approved"] or state.get("revisions", 0) > settings.max_revisions:
            return ["END"]  # aprobado, o reintentos agotados -> se entrega lo mejor disponible
        return [v["target"] or "analyst_agent"]  # rechazado -> vuelve al responsable
    if not has_notes and not has_analysis:
        return ["research_agent", "analyst_agent"]
    if not has_analysis:
        return ["analyst_agent"]
    if not has_notes:
        return ["research_agent", "validation"]  # analista primero: ¿hace falta contexto documental?
    return ["validation"]


def make_supervisor_node(llm, settings: Settings):
    decider = llm.with_structured_output(SupervisorDecision)

    async def supervisor_node(state: AgentState, config: RunnableConfig) -> dict:
        allowed = allowed_routes(state, settings)
        if len(allowed) == 1:
            nxt: Route = allowed[0]          # decisión forzada: no gastamos una llamada al LLM
        else:
            ctx = (f"Pregunta: {state['task']}\nOpciones permitidas: {allowed}\n"
                   f"notas={bool(state.get('research_notes'))} análisis={bool(state.get('analysis'))} "
                   f"veredicto={state.get('verdict')}")
            d: SupervisorDecision = await decider.ainvoke([("system", PROMPT), ("human", ctx)], config=config)
            nxt = d.next if d.next in allowed else allowed[0]   # el guard corrige decisiones inválidas

        update: dict = {"next": nxt, "steps": state.get("steps", 0) + 1,
                        "route": [*state.get("route", []), nxt]}
        if nxt == "END":
            v = state.get("verdict")
            warn = "" if v and v["approved"] else "\n\n⚠️ Entregado sin aprobación completa (reintentos o pasos agotados)."
            answer = f"{state.get('analysis') or state.get('research_notes') or 'No se pudo generar una respuesta.'}{warn}"
            update["final_answer"] = answer
            update["messages"] = [AIMessage(content=answer, name="assistant")]
        return update

    return supervisor_node


def route_from_supervisor(state: AgentState) -> Route:
    return state["next"]
