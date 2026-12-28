"""Carga y chunking de documentos Markdown con metadatos (source, category, chunk_id)."""
import re
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass
class Chunk:
    source: str      # nombre del archivo
    category: str    # subcarpeta de docs/ -> metadato filtrable
    chunk_id: int
    text: str

    def to_dict(self) -> dict:
        return asdict(self)


def split_text(text: str, size: int = 800, overlap: int = 100) -> list[str]:
    """Parte por párrafos respetando `size`; añade solapamiento entre chunks."""
    paras = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
    chunks: list[str] = []
    cur = ""
    for p in paras:
        # un párrafo gigante se corta duro
        pieces = [p[i:i + size] for i in range(0, len(p), size)] if len(p) > size else [p]
        for piece in pieces:
            if cur and len(cur) + len(piece) + 2 > size:
                chunks.append(cur)
                cur = (cur[-overlap:] + "\n\n" + piece) if overlap else piece
            else:
                cur = f"{cur}\n\n{piece}" if cur else piece
    if cur:
        chunks.append(cur)
    return chunks


def load_chunks(docs_dir: Path) -> list[Chunk]:
    out: list[Chunk] = []
    for path in sorted(docs_dir.rglob("*.md")):
        category = path.parent.name if path.parent != docs_dir else "general"
        for i, piece in enumerate(split_text(path.read_text(encoding="utf-8"))):
            out.append(Chunk(source=path.name, category=category, chunk_id=i, text=piece))
    return out


def corpus_fingerprint(docs_dir: Path) -> str:
    """Hash del contenido: si cambia el corpus, el índice se reconstruye."""
    import hashlib

    h = hashlib.sha256()
    for path in sorted(docs_dir.rglob("*.md")):
        h.update(str(path.relative_to(docs_dir)).encode())
        h.update(path.read_bytes())
    return h.hexdigest()
