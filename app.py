"""The web page: streamlit run app.py"""

import hmac
import logging
import threading
from dataclasses import dataclass, field
from datetime import date
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

import streamlit as st

from src.config import INDEX_DIR, Settings, load_passcode, load_settings, load_sources
from src.ingestion.chunk import format_date
from src.pipeline import Outcome, Pipeline
from src.query.pii import contains_pii
from src.responses import Response

logger = logging.getLogger("app")

STYLES = Path(__file__).parent / "src" / "ui" / "styles.css"
ICON = Path(__file__).parent / "static" / "icon.svg"  # Streamlit's own icons load from Google
TITLE = "Mutual Fund FAQ Assistant"
DISCLAIMER = "Facts-only. No investment advice."
EXAMPLES = (
    "What is the expense ratio of HDFC Mid Cap Fund?",
    "What is the exit load of HDFC Small Cap Fund?",
    "What is the minimum SIP for HDFC Large Cap Fund?",
)
TOPICS = (
    "expense ratio",
    "exit load",
    "minimum investment",
    "riskometer",
    "benchmark",
    "NAV",
    "fund size",
    "tax",
    "fund managers",
)
REMOVED = "Question removed"
UNAVAILABLE = "The assistant is unavailable right now. Please try again later."
FAILED = "Something went wrong, so I couldn't answer. Please try again."


@dataclass(frozen=True)
class Turn:
    question: str
    response: Response | None  # None after an unexpected error


@dataclass
class Chat:
    """One visitor's conversation. It lives in their session and is never saved."""

    turns: list[Turn] = field(default_factory=list)
    pending: str | None = None  # the question being answered
    problem: str | None = None  # why the last question was not accepted
    asked: int = 0  # never reset, so that a click on an outdated page can be recognised


def index_version() -> tuple:
    """Changes whenever an index file does.

    This covers every file, not only the manifest: if the index is read while an update
    is still being copied in, the files that arrive later cause another load.
    """
    files = sorted(path for path in INDEX_DIR.rglob("*") if path.is_file())
    return tuple((str(p), p.stat().st_mtime_ns, p.stat().st_size) for p in files)


class SharedPipeline:
    """The pipeline for the current index, shared by every visitor. It keeps no questions."""

    def __init__(self):
        self._lock = threading.Lock()  # so that visitors don't all load a new index at once
        self._pipeline: Pipeline | None = None
        self._version: tuple | None = None

    def get(self) -> Pipeline:
        """Load the index if it is new. If it cannot be loaded, keep the one in use."""
        with self._lock:
            try:
                version = index_version()
                if self._pipeline is None or version != self._version:
                    self._pipeline, self._version = Pipeline.load(), version
            except Exception as error:
                if self._pipeline is None:
                    raise
                logger.error("kept the old index: %s: %s", type(error).__name__, error)
            return self._pipeline


@st.cache_resource(show_spinner=False)
def shared_pipeline() -> SharedPipeline:
    return SharedPipeline()


# Actions


def unlock(passcode: str) -> None:
    """Check the passcode, and clear the box either way."""
    typed = st.session_state.passcode.strip()
    st.session_state.passcode = ""  # deleting it would leave the text in the browser
    # compare_digest takes the same time however much of the passcode is right.
    st.session_state.unlocked = hmac.compare_digest(typed.encode(), passcode.encode())


def ask(chat: Chat, question: str, asked: int) -> None:
    """Queue a question, unless this is a repeated click."""
    if chat.pending is None and chat.asked == asked:
        chat.pending, chat.problem = question, None
        chat.asked += 1


def submit(chat: Chat, limit: int, asked: int) -> None:
    """Check what was typed. A question that is too long is not cut, as that could change it."""
    question = st.session_state.question.strip()
    if not any(c.isalnum() for c in question):
        chat.problem = "Please type a question first."
        return
    if len(question) > limit:
        chat.problem = (
            f"Your question is too long ({len(question)} characters). "
            f"Please keep it to {limit} or fewer."
        )
        if contains_pii(question):
            st.session_state.question = ""
        return
    ask(chat, question, asked)
    st.session_state.question = ""


def clear(chat: Chat) -> None:
    if chat.pending is None:
        chat.turns.clear()
        chat.problem = None


def answer(chat: Chat, pipeline: Pipeline) -> None:
    """Answer the pending question.

    Another click can stop the script at any Streamlit call, so this makes none:
    the question would be answered, and charged to the LLM limits, twice.
    """
    question = chat.pending
    try:
        result = pipeline.run(question)
        shown = REMOVED if result.outcome == Outcome.PII else question
        turn = Turn(shown, result.response)
    except Exception as error:
        # Only the type: the message or traceback could quote the question.
        logger.error("question failed: %s", type(error).__name__)
        turn = Turn(REMOVED if contains_pii(question) else question, None)
    chat.turns.append(turn)
    chat.pending = None


# Display. Text that is not fixed must be escaped.


def show_frame() -> None:
    with st.container(key="header"):
        st.html(
            f'<header><span class="title">{TITLE}</span>'
            f'<span class="disclaimer" role="note">{DISCLAIMER}</span></header>'
        )
    names = [s.scheme_name.removesuffix(" Direct Growth") for s in load_sources()]
    schemes = "".join(f"<li>{escape(name)}</li>" for name in names)
    topics = "".join(f"<li>{topic}</li>" for topic in TOPICS)
    st.sidebar.html(
        f'<h2>Schemes covered</h2><ul class="schemes">{schemes}</ul>'
        '<p class="plan">Direct plan, Growth option only</p>'
        f'<h2>What you can ask about</h2><ul class="topics">{topics}</ul>'
    )


def show_notice(text: str) -> None:
    st.html(f'<div class="notice" role="status">{escape(text)}</div>')


def show_gate(passcode: str) -> None:
    with st.container(key="gate"):
        st.html(
            '<h1 class="welcome">Enter the passcode</h1>'
            '<p class="lead">This app is shared with a small group.</p>'
        )
        if st.session_state.get("unlocked") is False:  # not set before the first try
            show_notice("That passcode isn't right. Please try again.")
        with st.form("gate_form", border=False), st.container(horizontal=True, gap="small"):
            st.text_input(
                "Passcode",
                key="passcode",
                type="password",
                label_visibility="collapsed",
                autocomplete="off",
            )
            st.form_submit_button("Open", type="primary", on_click=unlock, args=(passcode,))


def show_welcome(chat: Chat) -> None:
    with st.container(key="welcome"):
        st.html(
            '<h1 class="welcome">Get quick facts about HDFC mutual funds</h1>'
            '<p class="lead">Every answer comes with its source and date.</p>'
        )
        for number, question in enumerate(EXAMPLES):
            st.button(
                question,
                key=f"example_{number}",
                on_click=ask,
                args=(chat, question, chat.asked),
                icon=":material/arrow_forward:",
                icon_position="right",
                width="stretch",
            )


def show_question(question: str) -> None:
    st.html(f'<div class="question"><p>{escape(question)}</p></div>')


def show_response(response: Response) -> None:
    site = urlsplit(response.source_url).netloc.removeprefix("www.")
    st.html(
        f'<article class="answer"><p>{escape(response.text)}</p><footer>'
        f'<a href="{escape(response.source_url)}" target="_blank" rel="noopener noreferrer">'
        f"Source: {escape(site)}</a>"
        f"<span>Last updated from sources: {format_date(response.updated_on)}</span>"
        "</footer></article>"
    )


def show_conversation(chat: Chat) -> None:
    with st.container(key="conversation"):
        st.button(
            "All examples",
            key="all_examples",
            on_click=clear,
            args=(chat,),
            icon=":material/arrow_back:",
            disabled=chat.pending is not None,
        )
        for turn in chat.turns:
            show_question(turn.question)
            if turn.response:
                show_response(turn.response)
            else:
                show_notice(FAILED)
        if chat.pending is not None:
            show_question(REMOVED if contains_pii(chat.pending) else chat.pending)


def scroll_to_latest(chat: Chat) -> None:
    """Bring the newest question into view. The script holds only numbers, never text."""
    # The numbers make the script differ, and so run again, whenever something is added.
    st.html(
        f"<script>/* {chat.asked}, {len(chat.turns)} */"
        "requestAnimationFrame(() => {"
        "const page = document.querySelector('[data-testid=stMain]');"
        "const latest = [...document.querySelectorAll('.question')].at(-1);"
        # Leave room for the header. scrollIntoView would also move the page's frame.
        "if (page && latest) page.scrollTop += latest.getBoundingClientRect().top - 87;"
        "});</script>",
        unsafe_allow_javascript=True,
    )


def show_question_box(chat: Chat, settings: Settings, available: bool) -> None:
    disabled = not available or chat.pending is not None
    with st.bottom, st.container(key="ask"):
        if chat.problem:
            show_notice(chat.problem)
        with st.form("ask_form", border=False), st.container(horizontal=True, gap="small"):
            st.text_input(
                "Ask a question about one scheme",
                key="question",
                placeholder="Ask about one scheme, e.g. exit load of HDFC Small Cap Fund",
                label_visibility="collapsed",
                autocomplete="off",
                disabled=disabled,
            )
            st.form_submit_button(
                "Ask",
                type="primary",
                on_click=submit,
                args=(chat, settings.max_question_chars, chat.asked),
                disabled=disabled,
            )
        st.html(
            '<p class="helper">'
            "Don't enter personal details such as PAN, Aadhaar or phone numbers.</p>"
        )


def main() -> None:
    st.set_page_config(page_title=TITLE, page_icon=ICON, layout="wide")
    st.html(STYLES)
    show_frame()
    passcode = load_passcode()
    if passcode and not st.session_state.get("unlocked"):
        show_gate(passcode)
        return
    settings = load_settings()
    chat: Chat = st.session_state.setdefault("chat", Chat())

    notice = st.empty()
    try:
        with notice, st.spinner("Getting things ready. The first time can take a minute."):
            pipeline = shared_pipeline().get()
    except Exception as error:
        # No question is involved yet, so the details are safe to log.
        logger.error("could not start: %s: %s", type(error).__name__, error)
        with notice:
            show_notice(UNAVAILABLE)
        show_question_box(chat, settings, available=False)
        return

    if (date.today() - pipeline.data_date).days > settings.staleness_limit_days:
        with notice:
            show_notice(
                f"This data was last updated on {format_date(pipeline.data_date)}, "
                "so some figures may have changed."
            )
    # Each view has its own place, and st.empty() clears the other one at once. In a
    # shared place, the old view would stay on the page until the answer was ready.
    if chat.turns or chat.pending is not None:
        st.empty()
        with st.container():
            show_conversation(chat)
    else:
        with st.container():
            show_welcome(chat)
        st.empty()
    waiting = st.empty()
    show_question_box(chat, settings, available=True)
    if chat.asked:
        scroll_to_latest(chat)

    if chat.pending is not None:
        with waiting, st.spinner("Looking this up…"):
            answer(chat, pipeline)
        st.rerun()


main()
