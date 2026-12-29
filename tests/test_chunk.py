import json
from datetime import date

import pytest

from src.config import load_sources
from src.ingestion.chunk import chunk_all, format_number, make_chunks, summarise
from src.ingestion.errors import IngestionError
from src.ingestion.validate import SchemeRecord

SOURCE = next(s for s in load_sources() if s.id == "hdfc-large-cap")
FACTS = {
    "category": "Equity",
    "sub_category": "Large Cap",
    "expense_ratio_pct": 1.0,
    "exit_load": "Exit load of 1% if redeemed within 1 year",
    "min_sip_inr": 100,
    "min_lumpsum_inr": 1000,  # really 100; different here so a mix-up would show
    "riskometer": "Very High",
    "benchmark": "NIFTY 100 Total Return Index",
    "fund_managers": ["Rahul Baijal", "Gopal Agrawal"],
    "nav_inr": 1272.418,
    "nav_date": date(2026, 12, 24),
    "fund_size_inr_crore": 41863.23,
    "lock_in": "not stated",
    "objective": "The scheme seeks growth.",
    "tax": "If you redeem within one year, returns are taxed at 20%.",
    "stamp_duty": "0.005% (from July 1st, 2020)",
    "launch_date": date(2013, 1, 1),
    "isin": "INF179K01YV8",
}


def make_record(**changes):
    return SchemeRecord(
        scheme_id=SOURCE.id,
        scheme_name=SOURCE.scheme_name,
        amc="HDFC Mutual Fund",
        source_url=SOURCE.url,
        fetched_at=date(2026, 12, 27),
        facts=FACTS | changes,
    )


def texts(**changes):
    return {chunk.topic: chunk.text for chunk in make_chunks(make_record(**changes))}


def run(tmp_path, record, tokens=10):
    """Save a record and chunk it, with a fixed token count for every chunk."""
    (tmp_path / f"{SOURCE.id}.json").write_text(record.model_dump_json(), encoding="utf-8")
    return chunk_all([SOURCE], lambda _: tokens, 512, tmp_path, tmp_path / "chunks.jsonl")


def test_chunk_text():
    name = "HDFC Large Cap Fund Direct Growth"

    assert texts() == {
        "costs": f"{name}: expense ratio (TER, annual fee) and stamp duty. The expense ratio "
        "is 1.00%. Stamp duty on investment is 0.005% (from July 1st, 2020).",
        "exit_load": f"{name}: exit load (fee for redeeming or withdrawing early). Exit load "
        "of 1% if redeemed within 1 year.",
        "investment_limits": f"{name}: minimum investment (SIP and lumpsum). The minimum SIP "
        "is ₹100. The minimum first lumpsum investment is ₹1,000.",
        "risk_benchmark": f"{name}: riskometer (risk level) and benchmark index. The "
        "riskometer level is Very High. The benchmark is NIFTY 100 Total Return Index.",
        "nav_size": f"{name}: NAV (price per unit) and fund size (AUM). The NAV was ₹1,272.418 "
        "on 24 Dec 2026. The fund size is ₹41,863.23 crore.",
        "tax": f"{name}: capital gains tax on redemption (STCG and LTCG). If you redeem "
        "within one year, returns are taxed at 20%.",
        "fund_profile": f"{name}: fund profile. Category: Equity, Large Cap. Fund house: HDFC "
        "Mutual Fund. ISIN: INF179K01YV8. Fund managers: Rahul Baijal, Gopal Agrawal. "
        "Investment objective: The scheme seeks growth.",
    }


def test_nil_exit_load_is_explained():
    assert texts(exit_load="Nil")["exit_load"].endswith("Nil, so there is no exit load.")


def test_lock_in_chunk_exists_only_when_stated():
    assert "lock_in" not in texts()
    assert texts(lock_in="3 years")["lock_in"].endswith("The lock-in period is 3 years.")


def test_launch_date_is_left_out():
    assert "2013" not in " ".join(texts().values())


@pytest.mark.parametrize(
    ("value", "min_decimals", "expected"),
    [
        (1.0, 2, "1.00"),
        (63.0, 2, "63.00"),
        (52.492, 2, "52.492"),
        (1272.418, 2, "1,272.418"),
        (3222.1, 2, "3,222.10"),
        (109847.79, 2, "1,09,847.79"),
        (12345678, 0, "1,23,45,678"),
        (100, 0, "100"),
    ],
)
def test_numbers_are_grouped_but_not_rounded(value, min_decimals, expected):
    assert format_number(value, min_decimals) == expected


def test_chunks_are_saved(tmp_path):
    run(tmp_path, make_record())
    lines = (tmp_path / "chunks.jsonl").read_text(encoding="utf-8").splitlines()

    assert len(lines) == 7
    first = json.loads(lines[0])
    assert first.pop("text").startswith(SOURCE.scheme_name)
    assert first == {
        "chunk_id": "hdfc-large-cap:costs",
        "scheme_id": "hdfc-large-cap",
        "topic": "costs",
        "source_url": SOURCE.url,
        "fetched_at": "2026-12-27",
    }


@pytest.mark.parametrize(
    ("record", "tokens", "message"),
    [
        (make_record(), 513, "hdfc-large-cap:costs: 513 tokens"),
        (make_record(objective="Growth and null"), 10, "fund_profile: contains the empty value"),
        (make_record().model_copy(update={"scheme_name": "Other"}), 10, "does not match"),
    ],
)
def test_failed_check_keeps_the_previous_file(tmp_path, record, tokens, message):
    saved = tmp_path / "chunks.jsonl"
    saved.write_text("previous", encoding="utf-8")

    with pytest.raises(IngestionError, match=message):
        run(tmp_path, record, tokens)

    assert saved.read_text(encoding="utf-8") == "previous"


def test_missing_record_is_reported(tmp_path):
    with pytest.raises(IngestionError, match="not found"):
        chunk_all([SOURCE], len, 512, tmp_path, tmp_path / "chunks.jsonl")


def test_duplicate_chunks_are_rejected(tmp_path):
    (tmp_path / f"{SOURCE.id}.json").write_text(make_record().model_dump_json(), encoding="utf-8")

    with pytest.raises(IngestionError, match="duplicate chunk IDs"):
        chunk_all([SOURCE, SOURCE], lambda _: 10, 512, tmp_path, tmp_path / "chunks.jsonl")


def test_summary_notes_an_unexpected_count():
    usual, extra = make_chunks(make_record()), make_chunks(make_record(lock_in="3 years"))

    assert "NOTE" not in summarise(usual, 1)
    assert "NOTE: expected 7" in summarise(extra, 1)
