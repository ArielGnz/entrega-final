"""Herramientas de los agentes. Entradas y salidas validadas con Pydantic;
todas son corrutinas (nada bloqueante dentro del event loop)."""
import re
import statistics
from dataclasses import dataclass

from langchain_core.tools import BaseTool, StructuredTool

from intelligence.config import Settings
from intelligence.db import run_select
from intelligence.rag import HybridRetriever
from intelligence.schemas import (
    SalesQueryInput, SalesQueryOutput, SearchDocsInput, StatsInput, StatsOutput,
)


@dataclass
class Deps:
    """Dependencias compartidas (inyectadas, no globales)."""
    settings: Settings
    retriever: HybridRetriever


def make_research_tools(deps: Deps) -> list[BaseTool]:
    async def search_documents(query: str, category: str | None = None, k: int = 4) -> str:
        args = SearchDocsInput(query=query, category=category, k=k)  # valida entrada
        out = await deps.retriever.search(args.query, k=args.k, category=args.category)
        return out.render()  # salida ya tipada (SearchDocsOutput)

    return [StructuredTool.from_function(
        coroutine=search_documents, name="search_documents", args_schema=SearchDocsInput,
        description=("Busca en la base documental (RAG híbrido BM25+embeddings). Devuelve fragmentos con "
                     "[Fuente: archivo#chunk]. category='market' para informes de mercado, "
                     "'fastapi' para documentación técnica de FastAPI."),
    )]


def make_analyst_tools(deps: Deps) -> list[BaseTool]:
    async def query_sales_db(sql: str) -> str:
        args = SalesQueryInput(sql=sql)
        out: SalesQueryOutput = await run_select(deps.settings.sales_db_path, args.sql)
        return out.render()

    async def compute_stats(values: list[float]) -> str:
        args = StatsInput(values=values)
        v = args.values
        var = (v[-1] - v[0]) / v[0] * 100 if len(v) > 1 and v[0] else None
        return StatsOutput(total=sum(v), mean=statistics.fmean(v), minimum=min(v),
                           maximum=max(v), variation_pct=var).render()

    return [
        StructuredTool.from_function(
            coroutine=query_sales_db, name="query_sales_db", args_schema=SalesQueryInput,
            description=("Ejecuta UN SELECT de solo lectura sobre ventas(region, producto, anio, unidades, "
                         "ingresos). Regiones: Norte, Sur, Este, Oeste. Productos: Laptop, Celular. Años: 2023, 2024."),
        ),
        StructuredTool.from_function(
            coroutine=compute_stats, name="compute_stats", args_schema=StatsInput,
            description="Suma, promedio, mínimo, máximo y variación % (último vs primero) de una lista de números.",
        ),
    ]


SOURCE_RE = re.compile(r"\[Fuente:\s*([^\]]+)\]")


def extract_sources(text: str) -> list[str]:
    seen: dict[str, None] = {}
    for m in SOURCE_RE.findall(text):
        seen[m.strip()] = None
    return list(seen)
