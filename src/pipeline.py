"""Answer a question, or explain why not: python -m src.pipeline

Add --debug to see the chunks behind each answer, the checks and the token counts.
"""

import argparse
import logging
import sys
import time
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from src.config import INDEX_RECORDS_DIR, load_links, load_settings, load_sources
from src.ingestion.chunk import load_record
from src.ingestion.embed import Embedder
from src.ingestion.errors import IngestionError
from src.ingestion.validate import SchemeRecord
from src.query.generator import write_draft
from src.query.intent import Classification, Intent, classify, classify_with_llm, match_topics
from src.query.llm import LLM, GroqLLM, LLMUnavailableError
from src.query.pii import contains_pii
from src.query.resolver import Resolver, Status
from src.query.retriever import RetrievedChunk, Retriever
from src.query.validator import NOT_FOUND, add_scheme_name, clean, validate
from src.responses import Responder, Response
from src.vector_store import IndexUnavailableError, VectorStore

logger = logging.getLogger(__name__)

MAX_DRAFTS = 2


class Outcome(StrEnum):
    ANSWER = "answer"  # written by the LLM and checked
    FALLBACK = "fallback"  # a fixed sentence, because the LLM gave no usable answer
    REPLY = "reply"  # a fixed reply, set by the intent
    PII = "pii"
    SCHEME_UNCLEAR = "scheme_unclear"
    PERFORMANCE = "performance"
    NOT_FOUND = "not_found"


@dataclass(frozen=True)
class Result:
    outcome: Outcome
    response: Response
    intent: Intent | None = None
    scheme_id: str | None = None
    chunks: tuple[RetrievedChunk, ...] = ()


class Pipeline:
    """Without an LLM, unclear questions are not classified and answers are fixed sentences."""

    def __init__(
        self,
        resolver: Resolver,
        retriever: Retriever,
        responder: Responder,
        records: dict[str, SchemeRecord],
        llm: LLM | None = None,
    ):
        self._resolver = resolver
        self._retriever = retriever
        self._responder = responder
        self._records = records
        self._llm = llm

    @classmethod
    def load(cls, use_llm: bool = True) -> "Pipeline":
        """Build from the project's config and index. Slow: it loads the model."""
        settings, sources = load_settings(), load_sources()
        store = VectorStore.load(settings.embedding_model)
        listed, indexed = {s.id for s in sources}, {c.scheme_id for c in store.chunks}
        if listed != indexed:
            raise IndexUnavailableError(
                f"index and sources.yaml differ on: {', '.join(sorted(listed ^ indexed))}; "
                "run python -m src.ingestion.build"
            )
        try:
            records = {source.id: load_record(source, INDEX_RECORDS_DIR) for source in sources}
        except IngestionError as error:
            raise IndexUnavailableError(
                f"the index has no usable records ({error}); run python -m src.ingestion.build"
            ) from error
        embedder = Embedder(settings.embedding_model, settings.embedding_revision)
        return cls(
            Resolver(sources),
            Retriever(store, embedder, settings),
            Responder(load_links(sources), sources),
            records,
            GroqLLM.from_environment(settings) if use_llm else None,
        )

    @property
    def data_date(self) -> date:
        """The oldest fetch date among the scheme pages."""
        return min(record.fetched_at for record in self._records.values())

    def run(self, question: str) -> Result:
        started = time.perf_counter()
        result = self._run(question)
        # Never log the question: it may hold personal data that the guard missed.
        logger.info(
            "outcome=%s intent=%s scheme=%s topics=%s ms=%.0f",
            result.outcome,
            result.intent,
            result.scheme_id,
            ",".join(item.chunk.topic for item in result.chunks),
            (time.perf_counter() - started) * 1000,
        )
        return result

    def _run(self, question: str) -> Result:
        if contains_pii(question):
            return Result(Outcome.PII, self._responder.pii_notice())

        classification = self._classify(question)
        intent = classification.intent
        if intent not in (Intent.FACTUAL, Intent.PERFORMANCE):
            return Result(Outcome.REPLY, self._responder.for_intent(classification), intent)

        resolution = self._resolver.resolve(question)
        if resolution.status != Status.MATCHED:
            response = self._responder.for_unresolved_scheme(resolution)
            return Result(Outcome.SCHEME_UNCLEAR, response, intent)

        scheme = resolution.schemes[0]
        if intent == Intent.PERFORMANCE:
            response = self._responder.performance(scheme)
            return Result(Outcome.PERFORMANCE, response, intent, scheme.id)

        chunks = self._retriever.retrieve(question, scheme)
        if not chunks:
            return Result(Outcome.NOT_FOUND, self._responder.not_found(), intent, scheme.id)
        outcome, response = self._answer(question, chunks, self._records[scheme.id])
        if outcome == Outcome.REPLY:
            return Result(outcome, response, Intent.UNCLEAR, scheme.id)
        return Result(outcome, response, intent, scheme.id, tuple(chunks))

    def _classify(self, question: str) -> Classification:
        classification = classify(question)
        # With no letters, such as "???", there is nothing for the LLM to read.
        readable = any(c.isalpha() for c in question)
        if classification.intent == Intent.UNCLEAR and self._llm and readable:
            try:
                return classify_with_llm(question, self._llm)
            except LLMUnavailableError:
                pass  # the user is asked to rephrase
        return classification

    def _answer(
        self, question: str, chunks: list[RetrievedChunk], record: SchemeRecord
    ) -> tuple[Outcome, Response]:
        """Use the first draft that passes every check, or else a fixed sentence."""
        topics = match_topics(question)
        if not set(topics) <= {item.chunk.topic for item in chunks}:
            # More facts were asked for than were retrieved. The LLM would say that the
            # rest are not in the sources, which is untrue.
            return Outcome.FALLBACK, self._responder.fixed_answer(topics, record)

        context = "\n".join(item.chunk.text for item in chunks)
        rejected = None
        for _ in range(MAX_DRAFTS if self._llm else 0):
            try:
                draft = clean(write_draft(self._llm, question, chunks, rejected))
            except LLMUnavailableError:
                break
            if NOT_FOUND.search(draft):
                return Outcome.NOT_FOUND, self._responder.not_found()
            draft = add_scheme_name(draft, record)
            rejection = validate(draft, record, context, self._resolver.sources)
            if rejection is None:
                return Outcome.ANSWER, self._responder.answer(draft.replace("\n", " "), record)
            logger.info("draft rejected: %s", rejection.check)
            rejected = (draft, rejection.problem)

        if not topics and rejected:
            # The LLM found an answer in the chunks, so the closest one is relevant.
            topics = [chunks[0].chunk.topic]
        if not topics:
            # Nothing says which fact was wanted.
            return Outcome.REPLY, self._responder.for_intent(Classification(Intent.UNCLEAR))
        return Outcome.FALLBACK, self._responder.fixed_answer(topics, record)


def describe(result: Result) -> str:
    """The response, with the details behind it."""
    details = [f"outcome: {result.outcome}"]
    if result.intent:
        details.append(f"intent: {result.intent}")
    if result.scheme_id:
        details.append(f"scheme: {result.scheme_id}")
    lines = [f"[{', '.join(details)}]"]
    lines.append(str(result.response))
    for number, item in enumerate(result.chunks, 1):
        keyword = ", keyword match" if item.keyword_match else ""
        lines.append(
            f"{number}. {item.chunk.topic} (similarity {item.similarity:.2f}{keyword})\n"
            f"   {item.chunk.text}"
        )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Ask about a scheme.")
    parser.add_argument("question", nargs="?", help="leave out to ask several, one per line")
    parser.add_argument("--debug", action="store_true", help="show chunks, checks and tokens")
    arguments = parser.parse_args()
    if arguments.debug:
        logging.basicConfig(format="%(name)s: %(message)s")
        logging.getLogger("src").setLevel(logging.INFO)
    show = describe if arguments.debug else lambda result: str(result.response)
    sys.stdout.reconfigure(encoding="utf-8")  # the chunks contain ₹

    try:
        pipeline = Pipeline.load()
    except IndexUnavailableError as error:
        print(error, file=sys.stderr)
        return 1

    if arguments.question is not None:
        print(show(pipeline.run(arguments.question)))
        return 0
    print("Ask a question, or press Enter to stop.")
    while True:
        try:
            question = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            return 0
        if not question:
            return 0
        print(show(pipeline.run(question)))


if __name__ == "__main__":
    sys.exit(main())
