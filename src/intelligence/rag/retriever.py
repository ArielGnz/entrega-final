"""Recuperación HÍBRIDA: BM25 (léxico, local) + búsqueda densa (Pinecone o local)
fusionadas con Reciprocal Rank Fusion, con filtro por metadato (category)."""
import asyncio
import logging
import re

from langchain_openai import OpenAIEmbeddings
from rank_bm25 import BM25Okapi

from intelligence.config import Settings
from intelligence.rag.chunking import Chunk, load_chunks
from intelligence.rag.dense import DenseBackend, LocalDense, PineconeDense, chunk_key
from intelligence.schemas import Hit, SearchDocsOutput

log = logging.getLogger(__name__)
RRF_K = 60


def tokenize(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def rrf_fuse(rankings: list[list], k: int = RRF_K) -> dict:
    """Reciprocal Rank Fusion: score(d) = sum_i 1 / (k + rank_i(d))."""
    scores: dict = {}
    for ranking in rankings:
        for rank, key in enumerate(ranking, start=1):
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
    return scores


class HybridRetriever:
    def __init__(self, settings: Settings, chunks: list[Chunk], dense: DenseBackend, embedder: OpenAIEmbeddings | None):
        self.settings, self.chunks, self.dense, self.embedder = settings, chunks, dense, embedder
        self._by_key = {chunk_key(c): i for i, c in enumerate(chunks)}
        self.bm25 = BM25Okapi([tokenize(c.text) for c in chunks])

    @classmethod
    async def create(cls, settings: Settings) -> "HybridRetriever":
        embedder = OpenAIEmbeddings(model=settings.embedding_model,
                                    api_key=settings.openai_api_key.get_secret_value() or None)
        chunks = await asyncio.to_thread(load_chunks, settings.docs_dir)
        if not chunks:
            raise RuntimeError(f"No se encontraron documentos .md en {settings.docs_dir}")
        backend = PineconeDense if settings.use_pinecone else LocalDense
        dense = await backend.create(settings, chunks, embedder)
        log.info("Retriever listo: %d chunks, backend denso=%s", len(chunks), dense.name)
        return cls(settings, chunks, dense, embedder)

    async def close(self) -> None:
        await self.dense.close()

    async def search(self, query: str, k: int | None = None, category: str | None = None) -> SearchDocsOutput:
        k = k or self.settings.retrieval_k
        allowed = [i for i, c in enumerate(self.chunks) if category is None or c.category == category]
        if not allowed:
            return SearchDocsOutput(query=query, hits=[])

        # 1) léxico (CPU, fuera del event loop)
        scores = await asyncio.to_thread(self.bm25.get_scores, tokenize(query))
        lexical = [chunk_key(self.chunks[i]) for i in sorted(allowed, key=lambda i: scores[i], reverse=True)
                   if scores[i] > 0][: k * 3]

        # 2) semántico (I/O async: embedding en OpenAI + query en Pinecone)
        qvec = await self.embedder.aembed_query(query)
        semantic = [key for key, _ in await self.dense.query(qvec, k * 3, category) if key in self._by_key]

        fused = rrf_fuse([lexical, semantic])
        top = sorted(fused, key=fused.get, reverse=True)[:k]
        hits = []
        for key in top:
            c = self.chunks[self._by_key[key]]
            hits.append(Hit(source=c.source, category=c.category, chunk_id=c.chunk_id,
                            score=round(fused[key], 5), text=c.text))
        return SearchDocsOutput(query=query, hits=hits)
