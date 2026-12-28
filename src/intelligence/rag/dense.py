"""Backends de búsqueda semántica (densa): Pinecone (async) o índice local en disco."""
import asyncio
import json
import logging
from typing import Protocol

import numpy as np
from langchain_openai import OpenAIEmbeddings

from intelligence.config import Settings
from intelligence.rag.chunking import Chunk, corpus_fingerprint

log = logging.getLogger(__name__)


class DenseBackend(Protocol):
    name: str
    async def query(self, vector: list[float], k: int, category: str | None) -> list[tuple[str, float]]:
        """Devuelve [(chunk_key, score)] ordenado; chunk_key = 'source#chunk_id'."""
    async def close(self) -> None: ...


def chunk_key(c: Chunk) -> str:
    return f"{c.source}#{c.chunk_id}"


def _normalize(m: np.ndarray) -> np.ndarray:
    return m / np.clip(np.linalg.norm(m, axis=1, keepdims=True), 1e-12, None)


# ----------------------------------------------------------------- Pinecone
class PineconeDense:
    name = "pinecone"

    def __init__(self, pc, index) -> None:
        self._pc, self._index = pc, index

    @classmethod
    async def create(cls, settings: Settings, chunks: list[Chunk], embedder: OpenAIEmbeddings) -> "PineconeDense":
        from pinecone import PineconeAsyncio, ServerlessSpec

        pc = PineconeAsyncio(api_key=settings.pinecone_api_key.get_secret_value())
        name = settings.index_name
        if not await pc.has_index(name):
            log.info("Creando índice Pinecone '%s'", name)
            dim = len(await embedder.aembed_query("dimension probe"))
            await pc.create_index(name=name, dimension=dim, metric="cosine",
                                  spec=ServerlessSpec(cloud=settings.pinecone_cloud, region=settings.pinecone_region))
            while not (await pc.describe_index(name)).status["ready"]:
                await asyncio.sleep(2)
        host = (await pc.describe_index(name)).host
        index = pc.IndexAsyncio(host=host)
        self = cls(pc, index)

        # Re-ingesta solo si cambió el corpus/modelo (huella guardada junto al índice local)
        fp_file = settings.index_dir / f"pinecone-{name}.json"
        fp = {"fingerprint": await asyncio.to_thread(corpus_fingerprint, settings.docs_dir),
              "model": settings.embedding_model}
        stats = await index.describe_index_stats()
        current = json.loads(fp_file.read_text()) if fp_file.exists() else None
        if current != fp or stats.total_vector_count == 0:
            await self._ingest(chunks, embedder)
            settings.index_dir.mkdir(parents=True, exist_ok=True)
            fp_file.write_text(json.dumps(fp), encoding="utf-8")
        else:
            log.info("Pinecone '%s' al día (%d vectores)", name, stats.total_vector_count)
        return self

    async def _ingest(self, chunks: list[Chunk], embedder: OpenAIEmbeddings) -> None:
        log.info("Ingestando %d chunks en Pinecone", len(chunks))
        vectors = await embedder.aembed_documents([c.text for c in chunks])
        records = [{"id": chunk_key(c), "values": v,
                    "metadata": {"source": c.source, "category": c.category, "chunk_id": c.chunk_id,
                                 "text": c.text}} for c, v in zip(chunks, vectors)]
        # IDs deterministas: re-ejecutar sobrescribe, no duplica
        for i in range(0, len(records), 100):
            await self._index.upsert(vectors=records[i:i + 100])
        await asyncio.sleep(2)  # consistencia eventual de Pinecone

    async def query(self, vector, k, category):
        res = await self._index.query(vector=vector, top_k=k, include_metadata=False,
                                      filter={"category": {"$eq": category}} if category else None)
        return [(m.id, float(m.score)) for m in res.matches]

    async def close(self) -> None:
        await self._index.close()
        await self._pc.close()


# -------------------------------------------------------------------- local
class LocalDense:
    name = "local"

    def __init__(self, chunks: list[Chunk], matrix: np.ndarray) -> None:
        self._chunks, self._matrix = chunks, matrix

    @classmethod
    async def create(cls, settings: Settings, chunks: list[Chunk], embedder: OpenAIEmbeddings) -> "LocalDense":
        settings.index_dir.mkdir(parents=True, exist_ok=True)
        npy, meta = settings.index_dir / "embeddings.npy", settings.index_dir / "chunks.json"
        fp = {"fingerprint": await asyncio.to_thread(corpus_fingerprint, settings.docs_dir),
              "model": settings.embedding_model}
        if npy.exists() and meta.exists() and json.loads(meta.read_text(encoding="utf-8")).get("fp") == fp:
            return cls(chunks, np.load(npy))
        vectors = await embedder.aembed_documents([c.text for c in chunks])
        matrix = _normalize(np.array(vectors, dtype=np.float32))
        np.save(npy, matrix)
        meta.write_text(json.dumps({"fp": fp}), encoding="utf-8")
        return cls(chunks, matrix)

    async def query(self, vector, k, category):
        q = _normalize(np.array([vector], dtype=np.float32))[0]
        sims = self._matrix @ q
        idx = [i for i in np.argsort(-sims) if category is None or self._chunks[i].category == category][:k]
        return [(chunk_key(self._chunks[i]), float(sims[i])) for i in idx]

    async def close(self) -> None:
        pass
