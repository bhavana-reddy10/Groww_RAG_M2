"""Turn processed records into searchable chunks: python -m src.ingestion.chunk"""

import re
import sys
from collections import Counter
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from src.config import CHUNKS_PATH, PROCESSED_DIR, Source, load_settings, load_sources
from src.ingestion.embed import Embedder
from src.ingestion.errors import IngestionError
from src.ingestion.validate import LOCK_IN_NOT_STATED, SchemeRecord

# Topic names, with the words people search for. Retrieval depends on these.
LABELS = {
    "costs": "expense ratio (TER, annual fee) and stamp duty",
    "exit_load": "exit load (fee for redeeming or withdrawing early)",
    "investment_limits": "minimum investment (SIP and lumpsum)",
    "risk_benchmark": "riskometer (risk level) and benchmark index",
    "nav_size": "NAV (price per unit) and fund size (AUM)",
    "tax": "capital gains tax on redemption (STCG and LTCG)",
    "fund_profile": "fund profile",
    "lock_in": "lock-in period",
}
EXPECTED_CHUNKS_PER_SCHEME = 7  # every topic except lock_in, which no page states
EMPTY_VALUE = re.compile(r"\b(None|null|nan|not stated)\b")


class Chunk(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chunk_id: str
    scheme_id: str
    topic: str
    text: str
    source_url: str
    fetched_at: date


def format_number(value: float, min_decimals: int = 0) -> str:
    """Group digits the Indian way (1,09,847.79), padding but never rounding."""
    whole, _, decimals = f"{Decimal(str(value)):f}".partition(".")
    decimals = decimals.rstrip("0").ljust(min_decimals, "0")
    head, tail = whole[:-3], whole[-3:]
    head = re.sub(r"(?<=\d)(?=(\d\d)+$)", ",", head)
    grouped = f"{head},{tail}" if head else tail
    return f"{grouped}.{decimals}" if decimals else grouped


def format_date(value: date) -> str:
    return f"{value.day} {value:%b %Y}"


def as_sentence(text: str) -> str:
    return text if text.endswith(".") else f"{text}."


def describe_topics(record: SchemeRecord) -> dict[str, str]:
    """Write the facts for each topic that has data.

    Launch date is left out: the pages do not show it, and some values look like
    the start of the Direct plan rather than of the fund.
    """
    facts = record.facts
    if facts.exit_load.rstrip(".").lower() == "nil":
        exit_load = "Nil, so there is no exit load."
    else:
        exit_load = as_sentence(facts.exit_load)

    topics = {
        "costs": f"The expense ratio is {format_number(facts.expense_ratio_pct, 2)}%. "
        f"Stamp duty on investment is {as_sentence(facts.stamp_duty)}",
        "exit_load": exit_load,
        "investment_limits": f"The minimum SIP is ₹{format_number(facts.min_sip_inr)}. "
        f"The minimum first lumpsum investment is ₹{format_number(facts.min_lumpsum_inr)}.",
        "risk_benchmark": f"The riskometer level is {facts.riskometer.value}. "
        f"The benchmark is {as_sentence(facts.benchmark)}",
        "nav_size": f"The NAV was ₹{format_number(facts.nav_inr, 2)} "
        f"on {format_date(facts.nav_date)}. "
        f"The fund size is ₹{format_number(facts.fund_size_inr_crore, 2)} crore.",
        "tax": as_sentence(facts.tax),
        "fund_profile": f"Category: {facts.category}, {facts.sub_category}. "
        f"Fund house: {record.amc}. ISIN: {facts.isin}. "
        f"Fund managers: {', '.join(facts.fund_managers)}. "
        f"Investment objective: {as_sentence(facts.objective)}",
    }
    if facts.lock_in != LOCK_IN_NOT_STATED:
        topics["lock_in"] = f"The lock-in period is {facts.lock_in}."
    return topics


def make_chunks(record: SchemeRecord) -> list[Chunk]:
    return [
        Chunk(
            chunk_id=f"{record.scheme_id}:{topic}",
            scheme_id=record.scheme_id,
            topic=topic,
            text=f"{record.scheme_name}: {LABELS[topic]}. {facts}",
            source_url=record.source_url,
            fetched_at=record.fetched_at,
        )
        for topic, facts in describe_topics(record).items()
    ]


def check_chunks(
    chunks: list[Chunk],
    scheme_names: dict[str, str],
    count_tokens: Callable[[str], int],
    max_tokens: int,
) -> None:
    """Stop if any chunk could mislead a reader or be cut off by the model."""
    for chunk in chunks:
        if not chunk.text.startswith(f"{scheme_names[chunk.scheme_id]}: "):
            raise IngestionError(f"{chunk.chunk_id}: does not start with the scheme name")
        if match := EMPTY_VALUE.search(chunk.text):
            raise IngestionError(f"{chunk.chunk_id}: contains the empty value {match[0]!r}")
        if (tokens := count_tokens(chunk.text)) > max_tokens:
            raise IngestionError(f"{chunk.chunk_id}: {tokens} tokens, limit is {max_tokens}")
    repeated = [i for i, n in Counter(c.chunk_id for c in chunks).items() if n > 1]
    if repeated:
        raise IngestionError(f"duplicate chunk IDs: {', '.join(repeated)}")


def load_record(source: Source, processed_dir: Path = PROCESSED_DIR) -> SchemeRecord:
    path = processed_dir / f"{source.id}.json"
    try:
        record = SchemeRecord.model_validate_json(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise IngestionError(
            f"{source.id}: {path.name} not found; run python -m src.ingestion.parse"
        ) from error
    except ValidationError as error:
        raise IngestionError(f"{source.id}: invalid processed record: {error}") from error
    if (record.scheme_id, record.scheme_name, record.source_url) != (
        source.id,
        source.scheme_name,
        source.url,
    ):
        raise IngestionError(f"{source.id}: processed record does not match sources.yaml")
    return record


def save_chunks(chunks: list[Chunk], path: Path = CHUNKS_PATH) -> None:
    """Write a temporary file first, so a crash cannot damage the previous one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        "".join(f"{chunk.model_dump_json()}\n" for chunk in chunks), encoding="utf-8"
    )
    temporary.replace(path)


def chunk_all(
    sources: list[Source],
    count_tokens: Callable[[str], int],
    max_tokens: int,
    processed_dir: Path = PROCESSED_DIR,
    path: Path = CHUNKS_PATH,
) -> list[Chunk]:
    """Create, check and save all chunks. If any check fails, nothing is saved."""
    records = [load_record(source, processed_dir) for source in sources]
    chunks = [chunk for record in records for chunk in make_chunks(record)]
    names = {record.scheme_id: record.scheme_name for record in records}
    check_chunks(chunks, names, count_tokens, max_tokens)
    save_chunks(chunks, path)
    return chunks


def summarise(chunks: list[Chunk], scheme_count: int) -> str:
    lines = [f"{len(chunks)} chunks", "", "Per scheme:"]
    lines += [f"  {name}: {n}" for name, n in Counter(c.scheme_id for c in chunks).items()]
    lines += ["", "Per topic:"]
    lines += [f"  {name}: {n}" for name, n in Counter(c.topic for c in chunks).items()]
    expected = scheme_count * EXPECTED_CHUNKS_PER_SCHEME
    if len(chunks) != expected:
        lines += ["", f"NOTE: expected {expected} chunks. Check which topics changed."]
    return "\n".join(lines)


def main() -> int:
    settings = load_settings()
    embedder = Embedder(settings.embedding_model, settings.embedding_revision)
    try:
        sources = load_sources()
        chunks = chunk_all(sources, embedder.count_tokens, embedder.max_tokens)
    except IngestionError as error:
        print(f"Chunking failed, nothing saved: {error}", file=sys.stderr)
        return 1
    print(summarise(chunks, len(sources)))
    print(f"\nSaved to {CHUNKS_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
