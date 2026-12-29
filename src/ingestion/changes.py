"""List what changed since an earlier build: python -m src.ingestion.changes OLD_RECORDS

The output is Markdown, for the summary of the daily refresh.
"""

import argparse
import html
import json
import sys
from pathlib import Path

from src.config import INDEX_RECORDS_DIR

# These change on most business days, so they are listed apart from the rest.
DAILY = {"nav_inr", "nav_date", "fund_size_inr_crore"}

Change = tuple[str, str, object, object]  # scheme ID, field, old value, new value


def load_facts(folder: Path) -> dict[str, dict]:
    """Read plain JSON, so records saved before a change to their fields still load."""
    records = (json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.glob("*.json")))
    return {r["scheme_id"]: {"scheme_name": r["scheme_name"], **r["facts"]} for r in records}


def find_changes(old: dict[str, dict], new: dict[str, dict]) -> list[Change]:
    """Compare every field. None stands for a scheme or field that is not there."""
    changes = []
    for scheme in sorted(old.keys() | new.keys()):
        before, after = old.get(scheme, {}), new.get(scheme, {})
        for field in dict.fromkeys([*before, *after]):
            if before.get(field) != after.get(field):
                changes.append((scheme, field, before.get(field), after.get(field)))
    return changes


def cell(value: object) -> str:
    """Show text from the pages as text, not as Markdown or HTML."""
    if value is None:
        return "–"
    text = ", ".join(map(str, value)) if isinstance(value, list) else str(value)
    return "<code>" + html.escape(text).replace("|", "&#124;") + "</code>"


def table(changes: list[Change]) -> str:
    rows = [f"| {s} | {f} | {cell(old)} | {cell(new)} |" for s, f, old, new in changes]
    return "\n".join(["| Scheme | Field | Before | After |", "|---|---|---|---|", *rows])


def report(changes: list[Change]) -> str:
    facts = [change for change in changes if change[1] not in DAILY]
    daily = [change for change in changes if change[1] in DAILY]
    parts = ["## Changed facts", table(facts) if facts else "None."]
    parts += ["## NAV and fund size", table(daily) if daily else "No change."]
    return "\n\n".join(parts)


def main() -> int:
    parser = argparse.ArgumentParser(description="List facts that differ from an earlier build.")
    parser.add_argument("old", type=Path, help="folder with the earlier build's records")
    old = load_facts(parser.parse_args().old)
    sys.stdout.reconfigure(encoding="utf-8")
    print(report(find_changes(old, load_facts(INDEX_RECORDS_DIR))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
