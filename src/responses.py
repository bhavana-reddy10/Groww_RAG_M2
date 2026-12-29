"""Fixed replies, and the link and date footer that every reply carries.

Every fixed reply has at most three sentences and repeats no part of the question.
"""

from dataclasses import dataclass
from datetime import date

from src.config import Link, Links, Source
from src.ingestion.chunk import as_sentence, format_date, format_number
from src.ingestion.validate import LOCK_IN_NOT_STATED, SchemeRecord
from src.query.intent import Classification, Intent, Reason
from src.query.resolver import Resolution, Status
from src.query.validator import MAX_SENTENCES, split_sentences

COVERAGE = (
    "expense ratio, exit load, minimum investment, riskometer level, benchmark, NAV, "
    "fund size, tax and fund managers"
)


@dataclass(frozen=True)
class Response:
    text: str
    source_url: str
    updated_on: date

    def __str__(self) -> str:
        return (
            f"{self.text}\n\nSource: {self.source_url}\n"
            f"Last updated from sources: {format_date(self.updated_on)}"
        )


INTENT_TEXT = {
    Intent.ADVISORY: "I can only share facts about mutual fund schemes, so I can't give advice, "
    "opinions or recommendations. If you also need a fact, such as an expense ratio or exit "
    "load, please ask for it on its own. SEBI's investor site explains how mutual funds work.",
    Intent.OUT_OF_SCOPE: "I answer factual questions about selected HDFC mutual fund schemes. "
    f"You can ask about a scheme's {COVERAGE}. AMFI's site covers mutual funds in general.",
    Intent.UNCLEAR: "I'm not sure what you're asking, so please rephrase your question. "
    f"Name one scheme and one fact, such as its {COVERAGE}.",
}
REASON_TEXT = {
    Reason.STATEMENTS: "How to get statements or capital gains reports isn't in my sources. "
    "AMFI's investor page is a starting point for investor services.",
    Reason.LOCK_IN: "Lock-in periods aren't in my sources, and none of the schemes I cover is an "
    "ELSS fund. AMFI's investor page explains the types of mutual fund.",
    Reason.PAST_VALUES: "My sources hold only the latest figures, so I can't give past values or "
    "changes over time. AMFI's investor page links to official mutual fund data.",
    Reason.OTHER_FACTS: "That information isn't in my sources. "
    f"I can help with a scheme's {COVERAGE}.",
    Reason.DEFINITION: "General definitions aren't in my sources, which cover only specific "
    "schemes. AMFI's investor page explains common mutual fund terms.",
    Reason.COMPARISON: "I don't compare or rank schemes. I can give you a fact about one scheme "
    "at a time, so please name the scheme you want.",
    Reason.LANGUAGE: "I can only understand questions in English. Please ask again in English, "
    "naming one scheme and one fact.",
}


def join_names(schemes: tuple[Source, ...], word: str = "or") -> str:
    return join_words([s.scheme_name.removesuffix(" Direct Growth") for s in schemes], word)


def join_words(names: list[str], word: str) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} {word} {names[-1]}"



ASK_SEPARATELY = "Please ask for the other facts separately."


def fixed_sentences(record: SchemeRecord) -> dict[str, str]:
    """An answer for each topic, for when the LLM cannot give one."""
    name, facts = record.scheme_name, record.facts
    exit_load = as_sentence(facts.exit_load)
    if facts.exit_load.rstrip(".").lower() == "nil":
        exit_load = f"{name} has no exit load."
    elif exit_load.startswith("Exit load of "):
        exit_load = f"{name} has an exit load of {exit_load.removeprefix('Exit load of ')}"
    else:
        exit_load = f"The exit load for {name} is: {exit_load}"

    sentences = {
        "costs": f"The expense ratio of {name} is {format_number(facts.expense_ratio_pct, 2)}%, "
        f"and stamp duty on investment is {as_sentence(facts.stamp_duty)}",
        "exit_load": exit_load,
        "investment_limits": f"The minimum SIP for {name} is ₹{format_number(facts.min_sip_inr)}, "
        f"and the minimum first lumpsum investment is ₹{format_number(facts.min_lumpsum_inr)}.",
        "risk_benchmark": f"The riskometer level of {name} is {facts.riskometer.value}, "
        f"and its benchmark is {as_sentence(facts.benchmark)}",
        "nav_size": f"The NAV of {name} was ₹{format_number(facts.nav_inr, 2)} on "
        f"{format_date(facts.nav_date)}, and its fund size is "
        f"₹{format_number(facts.fund_size_inr_crore, 2)} crore.",
        "tax": f"Tax on redeeming {name}: {as_sentence(facts.tax)}",
        "fund_profile": f"{name} (ISIN {facts.isin}) is a scheme of {record.amc} in the "
        f"{facts.category}, {facts.sub_category} category, and its fund managers are "
        f"{join_words(facts.fund_managers, 'and')}. "
        f"Its stated objective is: {as_sentence(facts.objective)}",
    }
    if facts.lock_in != LOCK_IN_NOT_STATED:
        sentences["lock_in"] = f"The lock-in period of {name} is {as_sentence(facts.lock_in)}"
    return sentences


class Responder:
    def __init__(self, links: Links, sources: list[Source]):
        self._links = links
        self._sources = tuple(sources)

    def for_intent(self, classification: Classification) -> Response:
        """Reply to a question that needs no scheme."""
        if classification.reason:
            return self._reply(REASON_TEXT[classification.reason])
        if classification.intent == Intent.ADVISORY:
            return self._reply(INTENT_TEXT[Intent.ADVISORY], self._links.education.sebi)
        return self._reply(INTENT_TEXT[classification.intent])

    def for_unresolved_scheme(self, resolution: Resolution) -> Response:
        """Ask for a scheme, or say that it is not covered."""
        every = join_names(self._sources, "and")
        if resolution.status == Status.AMBIGUOUS and len(resolution.schemes) == 1:
            text = (
                f"The closest scheme I cover is {join_names(resolution.schemes)}. "
                "If that is the one you mean, please ask again using its full name."
            )
        elif resolution.status == Status.AMBIGUOUS:
            text = (
                f"Which scheme do you mean: {join_names(resolution.schemes)}? "
                "Please ask again using its full name."
            )
        else:
            text = {
                Status.NOT_NAMED: f"Which scheme do you mean? I cover {every}. "
                "Please ask again with the scheme's name.",
                Status.SEVERAL: "I can answer about one scheme at a time. "
                f"Please ask again naming just one. I cover {every}.",
                Status.NOT_COVERED: f"I don't cover that scheme. I cover only {every}.",
                Status.OTHER_PLAN: "I cover only the Direct plan with the Growth option, and "
                "figures for other plans and options may differ. Please check the fund house's "
                "website for those.",
            }[resolution.status]
        return self._reply(text)

    def performance(self, scheme: Source) -> Response:
        """Link to the factsheet, but only if someone has checked the link."""
        name = join_names((scheme,))
        link = self._links.factsheets[scheme.amc]
        if link.verified_on is None:
            return self._reply(
                "I don't provide returns or performance figures. Please see the official "
                f"factsheet for {name} on the fund house's website."
            )
        return self._reply(
            "I don't provide returns or performance figures. "
            f"The fund house publishes them for {name} in its official factsheet, linked below.",
            link,
        )

    def answer(self, text: str, record: SchemeRecord) -> Response:
        """Add the scheme page's link and fetch date to an approved answer."""
        return Response(text, record.source_url, record.fetched_at)

    def fixed_answer(self, topics: list[str], record: SchemeRecord) -> Response:
        """State the stored facts for the topics, as far as three sentences allow."""
        available = fixed_sentences(record)
        wanted = [available[topic] for topic in topics if topic in available]
        text = " ".join(wanted)
        if len(split_sentences(text)) > MAX_SENTENCES:
            kept = []
            for item in wanted:
                if len(split_sentences(" ".join([*kept, item]))) >= MAX_SENTENCES:
                    break
                kept.append(item)
            # A single topic can be too long by itself. Joining keeps every condition.
            kept = kept or ["; ".join(s.rstrip(".") for s in split_sentences(wanted[0])) + "."]
            text = " ".join([*kept, ASK_SEPARATELY] if len(wanted) > len(kept) else kept)
        return self.answer(text, record)

    def pii_notice(self) -> Response:
        return self._reply(
            "Your question seemed to contain personal information, so I discarded it without "
            "saving it. Please ask again without details such as PAN, Aadhaar, account "
            "numbers, OTPs, emails or phone numbers."
        )

    def not_found(self) -> Response:
        return self._reply(REASON_TEXT[Reason.OTHER_FACTS])

    def _reply(self, text: str, link: Link | None = None) -> Response:
        link = link or self._links.education.amfi
        return Response(text, link.url, link.verified_on)
