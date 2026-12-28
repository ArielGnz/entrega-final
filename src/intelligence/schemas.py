"""Contratos de datos (Pydantic) en TODAS las fronteras del sistema:
API (entrada/salida), herramientas de los agentes (entrada/salida) y veredictos."""
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

Category = Literal["market", "fastapi"]
Route = Literal["research_agent", "analyst_agent", "validation", "END"]
Target = Literal["research_agent", "analyst_agent"]


# ----------------------------------------------------------------- API
class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=3, max_length=2000, description="Pregunta del usuario")
    thread_id: Optional[str] = Field(
        default=None, min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_\-:.]+$",
        description="Identificador de conversación. Mismo thread_id = misma memoria (checkpointer).",
    )

    @field_validator("question")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 3:
            raise ValueError("La pregunta es demasiado corta")
        return v


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    llm_calls: int = 0


class VerdictOut(BaseModel):
    approved: bool
    target: Optional[Target] = None
    feedback: str


class AskResponse(BaseModel):
    thread_id: str
    answer: str
    approved: bool = Field(description="True si Validation aprobó la respuesta final")
    revisions: int = Field(description="Rechazos de Validation durante la ejecución")
    route: list[str] = Field(description="Secuencia de nodos que ejecutó el supervisor")
    sources: list[str] = Field(description="Fuentes citadas por el agente investigador")
    usage: Usage
    cached: bool = False
    latency_ms: int


class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ThreadHistory(BaseModel):
    thread_id: str
    messages: list[Message]


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    checks: dict[str, str]


# --------------------------------------------------------- Tools: entradas
class SearchDocsInput(BaseModel):
    query: str = Field(min_length=2, description="Consulta en lenguaje natural")
    category: Optional[Category] = Field(
        default=None, description="Filtro por metadato: 'market' (informes de mercado) o 'fastapi' (documentación técnica)"
    )
    k: int = Field(default=4, ge=1, le=8)


class SalesQueryInput(BaseModel):
    sql: str = Field(min_length=7, max_length=1000, description="Una única sentencia SELECT sobre la tabla ventas")


class StatsInput(BaseModel):
    values: list[float] = Field(min_length=1, max_length=1000)


# ---------------------------------------------------------- Tools: salidas
class Hit(BaseModel):
    source: str
    category: str
    chunk_id: int
    score: float
    text: str


class SearchDocsOutput(BaseModel):
    query: str
    hits: list[Hit]

    def render(self) -> str:
        if not self.hits:
            return "Sin resultados."
        return "\n\n".join(
            f"[Fuente: {h.source}#{h.chunk_id}] ({h.category}) {h.text.strip()}" for h in self.hits
        )


class SalesQueryOutput(BaseModel):
    columns: list[str] = []
    rows: list[list] = []
    error: Optional[str] = None

    def render(self) -> str:
        if self.error:
            return f"ERROR: {self.error}"
        return f"columnas={self.columns}\n" + "\n".join(str(tuple(r)) for r in self.rows)


class StatsOutput(BaseModel):
    total: float
    mean: float
    minimum: float
    maximum: float
    variation_pct: Optional[float] = None

    def render(self) -> str:
        var = "n/a" if self.variation_pct is None else f"{self.variation_pct:.1f}%"
        return (f"suma={self.total:.2f} promedio={self.mean:.2f} min={self.minimum:.2f} "
                f"max={self.maximum:.2f} variacion_pct(ultimo vs primero)={var}")


# ------------------------------------------------- Salidas estructuradas LLM
class SupervisorDecision(BaseModel):
    next: Route
    reason: str


class ValidationVerdict(BaseModel):
    approved: bool
    target: Optional[Target] = Field(default=None, description="Quién debe corregir si no se aprueba")
    feedback: str
