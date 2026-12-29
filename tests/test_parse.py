import json
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from src.config import load_sources
from src.ingestion.errors import IngestionError
from src.ingestion.parse import extract_page_data, parse_all, parse_page
from src.ingestion.storage import make_raw_page, save_raw_page

# The real HDFC Large Cap page, trimmed, with stand-in contact details.
FIXTURE = (Path(__file__).parent / "fixtures" / "hdfc-large-cap.html").read_text(encoding="utf-8")
SOURCE = next(s for s in load_sources() if s.id == "hdfc-large-cap")
FETCHED_AT = datetime(2026, 12, 27, 8, tzinfo=UTC)


def make_page(html=FIXTURE, fetched_at=FETCHED_AT):
    return make_raw_page(SOURCE, html.encode("utf-8"), 200, fetched_at)


def parse(risk_label="Very High Risk", **changes):
    """Parse the fixture with some source fields changed; ... removes a field."""
    data = extract_page_data(BeautifulSoup(FIXTURE, "html.parser")) | changes
    data = {key: value for key, value in data.items() if value is not ...}
    page_json = json.dumps({"props": {"pageProps": {"mfServerSideData": data}}})
    return parse_page(
        SOURCE,
        make_page(
            f"<span>{risk_label}</span>"
            f'<script id="__NEXT_DATA__" type="application/json">{page_json}</script>'
        ),
    )


def test_saved_page_is_parsed():
    record = parse_page(SOURCE, make_page())

    assert record.scheme_name == "HDFC Large Cap Fund Direct Growth"
    assert record.amc == "HDFC Mutual Fund"
    assert record.source_url == SOURCE.url
    assert record.fetched_at == date(2026, 12, 27)
    assert record.facts.model_dump(mode="json") == {
        "category": "Equity",
        "sub_category": "Large Cap",
        "expense_ratio_pct": 1.0,  # not base_expense_ratio, 0.81
        "exit_load": "Exit load of 1% if redeemed within 1 year",
        "min_sip_inr": 100,
        "min_lumpsum_inr": 100,
        "riskometer": "Very High",  # not nfo_risk, Moderately High
        "benchmark": "NIFTY 100 Total Return Index",
        "fund_managers": [  # not fund_manager, Prashant Jain
            "Rahul Baijal",
            "Bhagyesh Kagalkar",
            "Gopal Agrawal",
        ],
        "nav_inr": 1272.418,
        "nav_date": "2026-12-24",
        "fund_size_inr_crore": 41863.23,
        "lock_in": "not stated",
        "objective": "The scheme seeks to provide long-term capital appreciation/income by "
        "investing predominantly in Large-Cap companies.",
        "tax": "If you redeem within one year, returns are taxed at 20%. If you redeem after "
        "one year, returns exceeding Rs 1.25 lakh in a financial year are taxed at 12.5%.",
        "stamp_duty": "0.005% (from July 1st, 2020)",
        "launch_date": "2013-01-01",
        "isin": "INF179K01YV8",
    }


def test_nil_exit_load_is_a_value():
    assert parse(exit_load="Nil").facts.exit_load == "Nil"


@pytest.mark.parametrize("value", [..., None, "", "--", "N/A"])
def test_missing_exit_load_is_an_error(value):
    with pytest.raises(IngestionError, match="hdfc-large-cap: .*exit_load"):
        parse(exit_load=value)


def test_stated_lock_in_is_kept():
    record = parse(lock_in={"years": 3, "months": None, "days": None})

    assert record.facts.lock_in == "3 years"


def test_text_is_cleaned():
    record = parse(description="Equity &amp; debt\u00a0 fund\n")

    assert record.facts.objective == "Equity & debt fund"


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"expense_ratio": ...}, "expense_ratio"),
        ({"expense_ratio": "0"}, "expense_ratio"),
        ({"expense_ratio": "-0.5"}, "expense_ratio"),
        ({"expense_ratio": "73"}, "expense_ratio"),
        ({"return_stats": []}, "return_stats.0.risk"),
        ({"return_stats": [{"risk": "Extreme"}]}, "riskometer"),
        ({"fund_manager_details": []}, "fund_managers"),
        ({"fund_manager_details": [{}]}, "fund_manager_details.0.person_name"),
        ({"category_info": {}}, "category_info.tax_impact"),
        ({"lock_in": ...}, "lock_in"),
        ({"lock_in": {"period": 3}}, "lock_in"),
        ({"nav_date": "2026-12-24"}, "nav_date"),
        ({"nav_date": "28-Dec-2026"}, "nav_date"),  # after the fetch date
        ({"isin": "123"}, "isin"),
        ({"scheme_name": "HDFC Renamed Fund"}, "scheme_name"),
    ],
)
def test_bad_field_stops_with_scheme_and_field_name(changes, field):
    with pytest.raises(IngestionError) as error:
        parse(**changes)

    assert str(error.value).startswith("hdfc-large-cap: ")
    assert field in str(error.value)


@pytest.mark.parametrize("label", ["High Risk", "Unknown"])
def test_risk_must_match_the_displayed_level(label):
    with pytest.raises(IngestionError, match="risk"):
        parse(risk_label=label)


@pytest.mark.parametrize("html", ["<p>Error</p>", '<script id="__NEXT_DATA__">{oops</script>'])
def test_page_without_usable_json_is_an_error(html):
    with pytest.raises(IngestionError, match="hdfc-large-cap: .*__NEXT_DATA__"):
        parse_page(SOURCE, make_page(html))


def test_fetch_date_is_in_indian_time():
    page = make_page(fetched_at=datetime(2026, 12, 27, 20, tzinfo=UTC))

    assert parse_page(SOURCE, page).fetched_at == date(2026, 12, 28)


def test_one_bad_page_leaves_existing_records_alone(tmp_path):
    other = next(s for s in load_sources() if s.id == "hdfc-mid-cap")
    raw, processed = tmp_path / "raw", tmp_path / "processed"
    save_raw_page(make_page(), raw)
    save_raw_page(make_raw_page(other, b"<p>Error</p>", 200, FETCHED_AT), raw)
    processed.mkdir()
    saved = processed / "hdfc-large-cap.json"
    saved.write_text("previous", encoding="utf-8")

    with pytest.raises(IngestionError, match="hdfc-mid-cap"):
        parse_all([SOURCE, other], raw, processed)

    assert saved.read_text(encoding="utf-8") == "previous"
