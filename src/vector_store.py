"""The search index: vectors, the chunks they came from, and a manifest."""

from pathlib import Path

import numpy as np
from pydantic import AwareDatetime, BaseModel, ConfigDict

from src.config import INDEX_DIR
from src.ingestion.chunk import Chunk, save_chunks

REBUILD = "run python -m src.ingestion.build"


class IndexUnavailableError(Exception):
    """The index is missing, damaged or built with another model."""


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    embedding_model: str
    dimensions: int
    chunk_count: int
    built_at: AwareDatetime
    source_hashes: dict[str, str]  # scheme ID to SHA-256 of its raw page


class VectorStore:
    """Row i of vectors belongs to chunks[i]. Creating a store checks that they agree."""

    def __init__(self, vectors: np.ndarray, chunks: list[Chunk], manifest: Manifest):
        expected = (manifest.chunk_count, manifest.dimensions)
        if not chunks or len(chunks) != manifest.chunk_count or vectors.shape != expected:
            raise IndexUnavailableError(
                f"index is inconsistent: {len(chunks)} chunks and vectors of shape "
                f"{vectors.shape}, manifest says {expected}; {REBUILD}"
            )
        # Also catches NaN, which is never close to 1.
        if not np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-3):
            raise IndexUnavailableError(f"index vectors are not normalised; {REBUILD}")
        self.vectors = vectors
        self.chunks = chunks
        self.manifest = manifest

    def save(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        np.save(folder / "vectors.npy", self.vectors)
        save_chunks(self.chunks, folder / "chunks.jsonl")
        (folder / "manifest.json").write_text(
            self.manifest.model_dump_json(indent=2) + "\n", encoding="utf-8"
        )

    @classmethod
    def load(cls, embedding_model: str, folder: Path = INDEX_DIR) -> "VectorStore":
        """Load the index, refusing one built with a different model."""
        try:
            manifest = Manifest.model_validate_json(
                (folder / "manifest.json").read_text(encoding="utf-8")
            )
            lines = (folder / "chunks.jsonl").read_text(encoding="utf-8").splitlines()
            chunks = [Chunk.model_validate_json(line) for line in lines]
            vectors = np.load(folder / "vectors.npy")
        except FileNotFoundError as error:
            name = Path(error.filename).name
            raise IndexUnavailableError(f"index file {name} not found; {REBUILD}") from error
        except (ValueError, EOFError) as error:  # includes pydantic's ValidationError
            raise IndexUnavailableError(f"index is damaged; {REBUILD}") from error
        if manifest.embedding_model != embedding_model:
            raise IndexUnavailableError(
                f"index was built with {manifest.embedding_model}, "
                f"but the settings name {embedding_model}; {REBUILD}"
            )
        return cls(vectors, chunks, manifest)

    def search(self, query_vector: np.ndarray, scheme_id: str) -> list[tuple[Chunk, float]]:
        """Return this scheme's chunks with their cosine similarity, best first.

        The scheme is required because different funds' chunks are nearly identical.
        """
        rows = [i for i, chunk in enumerate(self.chunks) if chunk.scheme_id == scheme_id]
        scores = self.vectors[rows] @ query_vector
        return [(self.chunks[rows[i]], float(scores[i])) for i in np.argsort(-scores)]
