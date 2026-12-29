from datetime import UTC, date, datetime

import numpy as np
import pytest

from src.config import load_settings, load_sources
from src.ingestion.chunk import Chunk
from src.query.retriever import Retriever
from src.vector_store import Manifest, VectorStore

SETTINGS = load_settings().model_copy(
    update={"top_k": 3, "score_threshold": 0.6, "keyword_boost": 0.1}
)
MID, SMALL = load_sources()[:2]
TOPICS = ["costs", "exit_load", "tax", "nav_size"]


def make_retriever(similarities, other_scheme=0.99):
    """Store chunks with chosen similarities to every question."""

    def row(similarity):
        return [similarity, (1 - similarity**2) ** 0.5]

    chunks, vectors = [], []
    for scheme, values in ((MID, similarities), (SMALL, [other_scheme] * len(TOPICS))):
        for topic, value in zip(TOPICS, values, strict=True):
            chunks.append(
                Chunk(
                    chunk_id=f"{scheme.id}:{topic}",
                    scheme_id=scheme.id,
                    topic=topic,
                    text=f"{scheme.scheme_name}: {topic}",
                    source_url=scheme.url,
                    fetched_at=date(2026, 12, 27),
                )
            )
            vectors.append(row(value))
    manifest = Manifest(
        embedding_model="fake",
        dimensions=2,
        chunk_count=len(chunks),
        built_at=datetime.now(UTC),
        source_hashes={},
    )

    class FakeEmbedder:
        def embed_query(self, question):
            return np.array([1.0, 0.0])

    return Retriever(VectorStore(np.array(vectors), chunks, manifest), FakeEmbedder(), SETTINGS)


def topics(found):
    return [item.chunk.topic for item in found]


def test_only_the_requested_scheme_is_searched():
    found = make_retriever([0.8, 0.7, 0.75, 0.65]).retrieve("anything", MID)

    assert {item.chunk.scheme_id for item in found} == {MID.id}
    assert topics(found) == ["costs", "tax", "exit_load"]


def test_keyword_topic_overtakes_a_slightly_closer_chunk():
    found = make_retriever([0.8, 0.75, 0.7, 0.65]).retrieve("exit load", MID)

    assert topics(found) == ["exit_load", "costs", "tax"]
    assert [item.keyword_match for item in found] == [True, False, False]
    assert found[0].similarity == pytest.approx(0.75)  # reported without the boost


def test_keyword_does_not_overrule_a_much_closer_chunk():
    found = make_retriever([0.9, 0.7, 0.6, 0.6]).retrieve("exit load", MID)

    assert topics(found)[0] == "costs"


def test_both_topics_of_a_double_question_are_returned():
    found = make_retriever([0.7, 0.72, 0.75, 0.76]).retrieve("expense ratio and exit load", MID)

    assert set(topics(found)[:2]) == {"costs", "exit_load"}


def test_boost_cannot_lift_an_unrelated_question_over_the_threshold():
    assert make_retriever([0.55, 0.55, 0.5, 0.5]).retrieve("exit load", MID) == []
