"""Measure retrieval on the real index: python -m tests.eval.run_retrieval [dev|holdout]

This runs without the LLM, so it uses none of the daily request limit.
It exits with 1 if a target is missed, which stops the daily refresh.
"""

import argparse
import sys
from pathlib import Path

import yaml

from src.config import load_settings, load_sources
from src.ingestion.embed import Embedder
from src.pipeline import Pipeline
from src.query.retriever import Retriever
from src.vector_store import VectorStore

QUESTIONS = Path(__file__).parent / "retrieval_questions.yaml"
TARGET = 0.95  # share of questions with all needed chunks retrieved


def missed_targets(
    found: int, answerable: int, wrongly_answered: int, wrong_scheme: int
) -> list[str]:
    missed = []
    if found < TARGET * answerable:
        missed.append(f"needed chunks found for {found} of {answerable}, below {TARGET:.0%}")
    if wrongly_answered:
        missed.append(f"{wrongly_answered} unanswerable questions were given chunks")
    if wrong_scheme:
        missed.append(f"{wrong_scheme} questions were given another scheme's chunks")
    return missed


def main() -> int:
    parser = argparse.ArgumentParser(description="Measure retrieval on the real index.")
    parser.add_argument("split", nargs="?", default="dev", choices=["dev", "holdout"])
    split = parser.parse_args().split
    settings, sources = load_settings(), load_sources()
    store = VectorStore.load(settings.embedding_model)
    embedder = Embedder(settings.embedding_model, settings.embedding_revision)
    retriever = Retriever(store, embedder, settings)
    pipeline = Pipeline.load(use_llm=False)

    answerable = found = first = answered = unanswerable = wrongly_answered = wrong_scheme = 0
    problems = []
    for item in yaml.safe_load(QUESTIONS.read_text(encoding="utf-8"))[split]:
        for source in sources:
            question = item["q"].format(source.scheme_name.removesuffix(" Direct Growth"))
            needed = set(item["topics"])
            result = pipeline.run(question)
            wrong_scheme += any(i.chunk.scheme_id != source.id for i in result.chunks)
            if not needed:
                unanswerable += 1
                if result.chunks:
                    wrongly_answered += 1
                    problems.append(f"should not be answered: {question}")
                continue
            topics = [i.chunk.topic for i in retriever.retrieve(question, source)]
            answerable += 1
            found += needed <= set(topics)
            first += needed == set(topics[: len(needed)])
            if not needed <= set(topics):
                problems.append(f"missed {sorted(needed)}, got {topics}: {question}")
            if needed <= {i.chunk.topic for i in result.chunks}:
                answered += 1
            elif not result.chunks:
                problems.append(f"stopped before retrieval ({result.intent}): {question}")

    print(f"{split}: {answerable} answerable and {unanswerable} unanswerable questions")
    print(f"Retriever, all needed chunks in the top {settings.top_k}: {found} of {answerable}")
    print(f"Retriever, needed chunks ranked first: {first} of {answerable}")
    print(f"Full pipeline, all needed chunks returned: {answered} of {answerable}")
    print(f"Unanswerable questions given chunks: {wrongly_answered} of {unanswerable}")
    print(f"Chunks from the wrong scheme: {wrong_scheme}")
    for problem in problems:
        print(f"  {problem}")
    missed = missed_targets(found, answerable, wrongly_answered, wrong_scheme)
    for target in missed:
        print(f"Target missed: {target}", file=sys.stderr)
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
