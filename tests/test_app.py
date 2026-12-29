"""The page, run by Streamlit's AppTest with a fake pipeline."""

from datetime import date, timedelta

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from src.config import PROJECT_ROOT, load_links, load_settings
from src.pipeline import Outcome, Pipeline, Result
from src.query.pii import contains_pii
from src.responses import Responder, Response
from src.vector_store import IndexUnavailableError
from tests.helpers import SOURCES

URL = SOURCES[0].url
RESPONDER = Responder(load_links(SOURCES), SOURCES)
SETTINGS = load_settings()
PAN = "ABCDE1234F"


class FakePipeline:
    def __init__(self):
        self.asked = []
        self.data_date = date.today()
        self.reply = Result(Outcome.ANSWER, Response("1% <i>load</i>.", URL, date(2026, 12, 27)))

    def run(self, question):
        self.asked.append(question)
        if isinstance(self.reply, Exception):
            raise self.reply
        if contains_pii(question):
            return Result(Outcome.PII, RESPONDER.pii_notice())
        return self.reply


@pytest.fixture
def fake(monkeypatch):
    pipeline = FakePipeline()
    st.cache_resource.clear()
    monkeypatch.setattr(Pipeline, "load", lambda: pipeline)
    monkeypatch.setattr("src.config.load_passcode", lambda: "")
    yield pipeline
    st.cache_resource.clear()


def open_page():
    page = AppTest.from_file(str(PROJECT_ROOT / "app.py"), default_timeout=30).run()
    assert not page.exception
    return page


def html(page):
    text = "\n".join(item.proto.body for item in page.get("html"))
    assert "Facts-only. No investment advice." in text  # on every view
    return text


def button(page, label):
    return next(b for b in page.button if b.label == label)


def ask(page, question):
    page.text_input(key="question").input(question)
    button(page, "Ask").click().run()
    assert not page.exception
    return html(page)


def test_passcode_is_needed_when_set(fake, monkeypatch, caplog):
    def load():
        raise AssertionError("loaded for a visitor without the passcode")

    monkeypatch.setattr("src.config.load_passcode", lambda: "right-code")
    monkeypatch.setattr(Pipeline, "load", load)

    def enter(page, code):
        page.text_input(key="passcode").input(code)
        button(page, "Open").click().run()
        assert not page.exception
        return html(page)

    page = open_page()
    assert "Enter the passcode" in html(page)
    assert "isn't right" not in html(page).replace("&#x27;", "'")
    assert [b.label for b in page.button] == ["Open"]
    for wrong in ("", "wrong-code", "पासकोड"):
        assert "isn't right" in enter(page, wrong).replace("&#x27;", "'")
        assert "Get quick facts" not in html(page)
        assert page.text_input(key="passcode").value == ""

    monkeypatch.setattr(Pipeline, "load", lambda: fake)
    assert "Get quick facts" in enter(page, " right-code ")
    assert '<article class="answer">' in ask(page, "a question")
    assert "right-code" not in str(page.session_state) + caplog.text
    assert "wrong-code" not in str(page.session_state) + caplog.text
    assert "Enter the passcode" in html(open_page())  # each session separately


def test_welcome_view(fake):
    page = open_page()
    text = html(page)

    assert "Get quick facts about HDFC mutual funds" in text
    for source in SOURCES:
        assert source.scheme_name.removesuffix(" Direct Growth") in text
    assert fake.asked == []


@pytest.mark.parametrize("number", range(3))
def test_examples_are_asked_once_and_answered(fake, number):
    page = open_page()
    example = page.button(key=f"example_{number}")
    example.click().run()
    text = html(page)

    assert fake.asked == [example.label]
    assert f'<div class="question"><p>{example.label}</p></div>' in text
    assert f'href="{URL}"' in text
    assert "Source: groww.in" in text
    assert "Last updated from sources: 27 Dec 2026" in text
    assert "Get quick facts" not in text


@pytest.mark.parametrize(
    "result",
    [
        Result(Outcome.NOT_FOUND, RESPONDER.not_found()),
        Result(Outcome.PERFORMANCE, RESPONDER.performance(SOURCES[0])),
    ],
)
def test_other_replies_look_like_answers(fake, result):
    fake.reply = result
    text = ask(open_page(), "a question")

    assert text.count('<article class="answer">') == 1
    assert 'class="notice"' not in text


def test_questions_are_added_below_and_cleared(fake):
    page = open_page()
    ask(page, "first")
    text = ask(page, "second")
    assert text.index("<p>first</p>") < text.index("<p>second</p>")
    assert page.text_input(key="question").value == ""

    button(page, "All examples").click().run()
    assert "<p>first</p>" not in html(page)
    assert "Get quick facts" in html(page)


def test_personal_data_is_not_shown_or_kept(fake):
    page = open_page()
    text = ask(page, f"My PAN is {PAN}")

    assert "<p>Question removed</p>" in text
    assert PAN not in text
    assert PAN not in str(page.session_state)


def test_markup_is_shown_as_text(fake):
    text = ask(open_page(), "<script>x</script> exit load")

    assert "&lt;script&gt;x&lt;/script&gt; exit load" in text
    assert "1% &lt;i&gt;load&lt;/i&gt;." in text


@pytest.mark.parametrize("question", ["", "   ", "???", "👍"])
def test_empty_questions_are_not_run(fake, question):
    assert "Please type a question first." in ask(open_page(), question)
    assert fake.asked == []


def test_long_questions_are_rejected_not_cut(fake):
    page = open_page()
    limit = SETTINGS.max_question_chars

    assert "too long" in ask(page, "a" * (limit + 1))
    assert page.text_input(key="question").value == "a" * (limit + 1)
    assert fake.asked == []

    assert "too long" not in ask(page, "a" * limit)
    assert fake.asked == ["a" * limit]


def test_long_question_with_personal_data_is_not_kept(fake):
    page = open_page()
    ask(page, f"My PAN is {PAN} " + "word " * SETTINGS.max_question_chars)

    assert PAN not in str(page.session_state)


def test_errors_are_friendly_and_do_not_log_the_question(fake, caplog):
    fake.reply = RuntimeError("secret detail about my question")
    page = open_page()
    text = ask(page, "my question")

    assert "Something went wrong" in text
    assert "secret" not in text
    assert "RuntimeError" in caplog.text
    assert "my question" not in caplog.text
    fake.reply = Result(Outcome.NOT_FOUND, RESPONDER.not_found())
    assert '<article class="answer">' in ask(page, "again")


def test_missing_index_shows_a_notice(fake, monkeypatch, caplog):
    def fail():
        raise IndexUnavailableError("index file not found")

    monkeypatch.setattr(Pipeline, "load", fail)
    page = open_page()

    assert "unavailable" in html(page)
    assert "index file" not in html(page)
    assert "index file not found" in caplog.text
    assert page.text_input(key="question").disabled
    assert button(page, "Ask").disabled


@pytest.fixture
def index_file(fake, monkeypatch, tmp_path):
    monkeypatch.setattr("src.config.INDEX_DIR", tmp_path)
    path = tmp_path / "records" / "scheme.json"
    path.parent.mkdir()
    path.write_text("old")
    return path


def test_new_index_is_loaded_once_without_a_restart(fake, index_file, monkeypatch):
    page = open_page()
    ask(page, "first")
    new, loads = FakePipeline(), []
    monkeypatch.setattr(Pipeline, "load", lambda: loads.append(1) or new)

    ask(page, "second")
    assert (fake.asked, new.asked, loads) == (["first", "second"], [], [])

    index_file.write_text("new data")
    assert "<p>first</p>" in ask(page, "third")  # the conversation is kept
    ask(open_page(), "fourth")
    assert (new.asked, loads) == (["third", "fourth"], [1])


def test_damaged_new_index_keeps_the_old_one(fake, index_file, monkeypatch, caplog):
    page = open_page()

    def fail():
        raise IndexUnavailableError("index is damaged")

    monkeypatch.setattr(Pipeline, "load", fail)
    index_file.write_text("damaged")
    assert '<article class="answer">' in ask(page, "first")
    assert "kept the old index" in caplog.text

    repaired = FakePipeline()
    monkeypatch.setattr(Pipeline, "load", lambda: repaired)
    ask(page, "second")
    assert (fake.asked, repaired.asked) == (["first"], ["second"])


@pytest.mark.parametrize(("extra_days", "shown"), [(0, False), (1, True)])
def test_old_data_shows_a_notice(fake, extra_days, shown):
    fake.data_date = date.today() - timedelta(days=SETTINGS.staleness_limit_days + extra_days)

    assert ("This data was last updated on" in html(open_page())) is shown


def test_sessions_are_separate(fake):
    first, second = open_page(), open_page()
    ask(first, "only in the first")

    assert "only in the first" not in html(second.run())
