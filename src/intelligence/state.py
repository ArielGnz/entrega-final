"""Estado compartido del grafo. Es lo que persiste el checkpointer por thread_id."""
from typing import Annotated, Optional, TypedDict

from langgraph.graph.message import add_messages

from intelligence.schemas import Route, VerdictOut


class AgentState(TypedDict, total=False):
    messages: Annotated[list, add_messages]  # memoria conversacional (pregunta/respuesta por turno)
    task: str                                # pregunta del turno actual
    research_notes: str                      # salida del Research Agent
    analysis: str                            # salida del Analyst Agent
    evidence: str                            # log real de tools del analista (lo audita Validation)
    verdict: Optional[dict]                  # último VerdictOut (dict) de Validation
    next: Route                              # decisión del Supervisor
    revisions: int                           # rechazos acumulados en este turno
    steps: int                               # pasos del supervisor en este turno
    route: list[str]                         # traza de nodos visitados
    final_answer: str


def new_turn_input(task: str, human_message) -> dict:
    """Entrada de un turno nuevo: reinicia el trabajo del turno pero conserva `messages`."""
    return {
        "messages": [human_message], "task": task, "research_notes": "", "analysis": "", "evidence": "",
        "verdict": None, "revisions": 0, "steps": 0, "route": [], "final_answer": "",
    }


def verdict_of(state: AgentState) -> Optional[VerdictOut]:
    return VerdictOut(**state["verdict"]) if state.get("verdict") else None
