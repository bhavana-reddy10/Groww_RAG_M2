import pytest

from src.ingestion import changes
from src.ingestion.changes import find_changes, load_facts, report
from tests.eval.run_retrieval import missed_targets
from tests.helpers import make_record


def save(folder, *records):
    folder.mkdir()
    for record in records:
        (folder / f"{record.scheme_id}.json").write_text(
            record.model_dump_json(), encoding="utf-8"
        )
    return folder


def test_changes_are_listed_apart_from_daily_figures(tmp_path, monkeypatch, capsys):
    old = save(tmp_path / "old", make_record())
    new = save(tmp_path / "new", make_record(expense_ratio_pct=0.8, nav_inr=231.5))
    monkeypatch.setattr(changes, "INDEX_RECORDS_DIR", new)
    monkeypatch.setattr("sys.argv", ["changes", str(old)])

    assert changes.main() == 0
    facts, daily = capsys.readouterr().out.split("## NAV and fund size")
    assert (
        "| hdfc-mid-cap | expense_ratio_pct | <code>0.73</code> | <code>0.8</code> |" in facts
    )
    assert "nav_inr" not in facts
    assert "| hdfc-mid-cap | nav_inr | <code>230.813</code> | <code>231.5</code> |" in daily


def test_same_facts_give_no_changes(tmp_path):
    facts = load_facts(save(tmp_path / "old", make_record()))

    assert find_changes(facts, facts) == []
    assert "None." in report([])
    assert "No change." in report([])


def test_added_and_removed_schemes_are_listed(tmp_path):
    facts = load_facts(save(tmp_path / "old", make_record()))

    assert ("hdfc-mid-cap", "exit_load", None, facts["hdfc-mid-cap"]["exit_load"]) in (
        find_changes({}, facts)
    )
    assert all(new is None for *_, new in find_changes(facts, {}))


def test_page_text_cannot_change_the_summary():
    text = report([("s", "exit_load", ["A", "B"], "<img src=x> | [x](http://y)")])

    assert "<code>A, B</code>" in text
    assert "<img" not in text
    assert text.count("|") == 15  # the table's own


@pytest.mark.parametrize(
    ("counts", "missed"),
    [
        ((165, 165, 0, 0), 0),
        ((95, 100, 0, 0), 0),
        ((94, 100, 0, 0), 1),
        ((100, 100, 1, 0), 1),
        ((100, 100, 0, 1), 1),
        ((0, 100, 1, 1), 3),
    ],
)
def test_retrieval_targets(counts, missed):
    assert len(missed_targets(*counts)) == missed
