"""Turn saved pages into clean records: python -m src.ingestion.parse"""

import html
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from src.config import PROCESSED_DIR, RAW_DIR, Source, load_sources
from src.ingestion.errors import IngestionError
from src.ingestion.storage import RawPage, load_raw_page
from src.ingestion.validate import LOCK_IN_NOT_STATED, RiskLevel, SchemeRecord, validate_record

INDIA_TIME = timezone(timedelta(hours=5, minutes=30))
RISK_LABEL = re.compile(rf"^\s*({'|'.join(RiskLevel)}) Risk\s*$")


def require(data, *path):
    """Follow a path of keys and indexes, naming it if any step is missing."""
    value = data
    for step in path:
        try:
            value = value[step]
        except (KeyError, IndexError, TypeError):
            value = None
        if value is None:
            raise IngestionError(f"missing field {'.'.join(map(str, path))}")
    return value


def clean_text(value) -> str:
    """Decode HTML entities and collapse whitespace, including non-breaking spaces."""
    return " ".join(html.unescape(str(value)).split())


def parse_date(value: str, field: str) -> date:
    try:
        return datetime.strptime(value, "%d-%b-%Y").date()
    except (TypeError, ValueError) as error:
        raise IngestionError(f"{field}: unexpected date {value!r}") from error


def parse_lock_in(lock_in: dict) -> str:
    """Empty values mean the page does not say, not that there is no lock-in."""
    if not isinstance(lock_in, dict) or not {"years", "months", "days"} <= lock_in.keys():
        raise IngestionError(f"lock_in: unexpected value {lock_in!r}")
    parts = [f"{lock_in[unit]} {unit}" for unit in ("years", "months", "days") if lock_in[unit]]
    return " ".join(parts) or LOCK_IN_NOT_STATED


def extract_page_data(soup: BeautifulSoup) -> dict:
    script = soup.find("script", id="__NEXT_DATA__")
    if script is None or not script.string:
        raise IngestionError("page has no __NEXT_DATA__ JSON")
    try:
        page_json = json.loads(script.string)
    except json.JSONDecodeError as error:
        raise IngestionError(f"__NEXT_DATA__ is not valid JSON: {error}") from error
    return require(page_json, "props", "pageProps", "mfServerSideData")


def extract_displayed_risk(soup: BeautifulSoup) -> str:
    """Read the risk label a visitor sees, such as "Very High Risk"."""
    levels = {RISK_LABEL.match(text)[1] for text in soup.find_all(string=RISK_LABEL)}
    if len(levels) != 1:
        raise IngestionError(f"expected one displayed risk level, found {sorted(levels)}")
    return levels.pop()


def extract_facts(data: dict) -> dict:
    """Copy the allowed fields only (architecture section 4.3).

    Several similar fields are wrong or outdated, so do not swap these for
    nfo_risk, fund_manager, base_expense_ratio or category_info.category.
    """
    managers = require(data, "fund_manager_details")
    return {
        "category": clean_text(require(data, "category")),
        "sub_category": clean_text(require(data, "sub_category")),
        "expense_ratio_pct": require(data, "expense_ratio"),
        "exit_load": clean_text(require(data, "exit_load")),
        "min_sip_inr": require(data, "min_sip_investment"),
        "min_lumpsum_inr": require(data, "min_investment_amount"),
        "riskometer": clean_text(require(data, "return_stats", 0, "risk")),
        "benchmark": clean_text(require(data, "benchmark_name")),
        "fund_managers": [
            clean_text(require(data, "fund_manager_details", i, "person_name"))
            for i in range(len(managers))
        ],
        "nav_inr": require(data, "nav"),
        "nav_date": parse_date(require(data, "nav_date"), "nav_date"),
        "fund_size_inr_crore": require(data, "aum"),
        "lock_in": parse_lock_in(require(data, "lock_in")),
        "objective": clean_text(require(data, "description")),
        "tax": clean_text(require(data, "category_info", "tax_impact")),
        "stamp_duty": clean_text(require(data, "stamp_duty")),
        "launch_date": parse_date(require(data, "launch_date"), "launch_date"),
        "isin": require(data, "isin"),
    }


def parse_page(source: Source, page: RawPage) -> SchemeRecord:
    soup = BeautifulSoup(page.content, "html.parser")
    try:
        data = extract_page_data(soup)
        record = {
            "scheme_id": source.id,
            "scheme_name": clean_text(require(data, "scheme_name")),
            "amc": clean_text(require(data, "fund_house")),
            "source_url": source.url,
            "fetched_at": page.metadata.fetched_at.astimezone(INDIA_TIME).date(),
            "facts": extract_facts(data),
        }
        displayed_risk = extract_displayed_risk(soup)
    except IngestionError as error:
        raise IngestionError(f"{source.id}: {error}") from error
    return validate_record(source, record, displayed_risk)


def parse_all(
    sources: list[Source], raw_dir: Path = RAW_DIR, processed_dir: Path = PROCESSED_DIR
) -> list[SchemeRecord]:
    """Parse every page, then save the records. If any fails, nothing is saved."""
    records = [parse_page(source, load_raw_page(source, raw_dir)) for source in sources]
    processed_dir.mkdir(parents=True, exist_ok=True)
    for record in records:
        (processed_dir / f"{record.scheme_id}.json").write_text(
            record.model_dump_json(indent=2) + "\n", encoding="utf-8"
        )
    return records


def main() -> int:
    try:
        records = parse_all(load_sources())
    except IngestionError as error:
        print(f"Parse failed, nothing saved: {error}", file=sys.stderr)
        return 1
    print(f"Saved {len(records)} records to {PROCESSED_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
