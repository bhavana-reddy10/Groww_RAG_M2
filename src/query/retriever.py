"""Find the chunks that hold the answer to a factual question about one scheme.

Hybrid ranking: embedding similarity plus a boost for topics named by keyword.
Every chunk repeats its scheme name, so one scheme's chunks all score close together
and similarity alone sometimes ranks the wrong topic first.
"""

from dataclasses import dataclass

from src.config import Settings, Source
from src.ingestion.chunk import Chunk
from src.ingestion.embed import Embedder
from src.query.intent import match_topics
from src.vector_store import VectorStore


@dataclass(frozen=True)
class RetrievedChunk:
    chunk: Chunk
    similarity: float  # cosine, before any boost
    keyword_match: bool

    def score(self, boost: float) -> float:
        return self.similarity + boost * self.keyword_match


class Retriever:
    def __init__(self, store: VectorStore, embedder: Embedder, settings: Settings):
        self._store = store
        self._embedder = embedder
        self._settings = settings

    def retrieve(self, question: str, scheme: Source) -> list[RetrievedChunk]:
        """Return the best chunks, best first, or nothing if none is similar enough.

        The threshold only stops unrelated questions. One about a fact we lack, such as
        the launch date, scores as high as an answerable one; intent.py handles those.
        """
        topics = match_topics(question)
        found = [
            RetrievedChunk(chunk, similarity, chunk.topic in topics)
            for chunk, similarity in self._store.search(
                self._embedder.embed_query(question), scheme.id
            )
        ]
        if not found or found[0].similarity < self._settings.score_threshold:
            return []
        found.sort(key=lambda item: item.score(self._settings.keyword_boost), reverse=True)
        return found[: self._settings.top_k]
