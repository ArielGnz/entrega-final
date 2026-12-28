"""Fábrica del LLM (cliente async de langchain-openai) y tracker de uso de tokens."""
from typing import Any

from langchain_core.callbacks import AsyncCallbackHandler
from langchain_openai import ChatOpenAI

from intelligence.config import Settings
from intelligence.schemas import Usage


def make_llm(settings: Settings) -> ChatOpenAI:
    return ChatOpenAI(
        model=settings.llm_model,  # viene de LLM_MODEL, nunca hard-codeado
        temperature=0,
        api_key=settings.openai_api_key.get_secret_value() or None,
        max_retries=3,
        timeout=60,
    )


class UsageTracker(AsyncCallbackHandler):
    """Acumula tokens y nº de llamadas al LLM de una ejecución (para la respuesta de la API)."""

    def __init__(self) -> None:
        self.usage = Usage()

    async def on_llm_end(self, response: Any, **kwargs: Any) -> None:
        self.usage.llm_calls += 1
        for gens in response.generations:
            for g in gens:
                um = getattr(getattr(g, "message", None), "usage_metadata", None)
                if um:
                    self.usage.input_tokens += um.get("input_tokens", 0)
                    self.usage.output_tokens += um.get("output_tokens", 0)
                    self.usage.total_tokens += um.get("total_tokens", 0)
