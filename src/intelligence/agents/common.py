"""Bucle de agente con herramientas, 100% async y con auto-corrección de errores de tools."""
import logging

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AnyMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool
from pydantic import ValidationError

log = logging.getLogger(__name__)


def history_text(messages: list[AnyMessage], max_turns: int = 3) -> str:
    """Últimos turnos de la conversación (excluye la pregunta actual, que es la última)."""
    prev = [m for m in messages[:-1] if m.type in ("human", "ai")][-2 * max_turns:]
    return "\n".join(f"{'Usuario' if m.type == 'human' else 'Asistente'}: {m.content}" for m in prev)


async def run_tool_agent(llm: BaseChatModel, system: str, prompt: str, tools: list[BaseTool],
                         max_steps: int = 6, config: dict | None = None) -> tuple[str, str]:
    """Devuelve (texto final, evidencia). La evidencia es el log de llamadas a herramientas y sus
    resultados reales: Validation la usa para contrastar las cifras contra su origen."""
    log_lines: list[str] = []
    by_name = {t.name: t for t in tools}
    bound = llm.bind_tools(tools)
    msgs: list[BaseMessage] = [SystemMessage(system), HumanMessage(prompt)]
    for _ in range(max_steps):
        ai = await bound.ainvoke(msgs, config=config)
        msgs.append(ai)
        if not ai.tool_calls:
            return (ai.content if isinstance(ai.content, str) else str(ai.content)), "\n".join(log_lines)
        for call in ai.tool_calls:
            try:
                out = await by_name[call["name"]].ainvoke(call["args"], config=config)
            except (ValidationError, KeyError) as e:
                # el error vuelve al modelo para que corrija su llamada
                out = f"ERROR de validación en la herramienta '{call['name']}': {e}"
                log.warning(out)
            msgs.append(ToolMessage(str(out), tool_call_id=call["id"]))
            log_lines.append(f"- {call['name']}({call['args']}) -> {str(out)[:600]}")
    # se agotaron los pasos: pedimos una síntesis sin herramientas
    msgs.append(HumanMessage("Responde ahora con lo que ya tienes, sin llamar más herramientas."))
    final = await llm.ainvoke(msgs, config=config)
    return (final.content if isinstance(final.content, str) else str(final.content)), "\n".join(log_lines)
