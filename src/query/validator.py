"""Check an LLM draft before anyone sees it.

The checks lean towards rejecting, because a rejected draft only means that a fixed
sentence with the same facts is shown instead. Known limit: a false claim that
contains no figure, name or opinion word is not detected.
"""

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal

from src.config import Source
from src.ingestion.validate import SchemeRecord
from src.query.resolver import OTHER_AMCS

MAX_SENTENCES = 3
NOT_FOUND = re.compile(r"\bNOT[_ ]FOUND\b")


@dataclass(frozen=True)
class Rejection:
    check: str  # safe to log
    problem: str  # sent to the LLM; may quote the draft, so never log it


# --- Text ---

SENTENCE_BREAK = re.compile(
    r"(?<!\brs\.)(?<!\bltd\.)(?<!\bno\.)(?<!\bapprox\.)(?<!\bi\.e\.)(?<!\be\.g\.)"
    r"(?:(?<=[.!?])|(?<=[.!?][)\"'”]))\s+"
    r"|(?<=[a-z%)][.!?])(?=(?-i:[A-Z]))|\n+",
    re.I,
)


def split_sentences(text: str) -> list[str]:
    """Split into sentences, but not at "0.73%" or "Rs. 100". A new line starts a new one."""
    return [part for part in SENTENCE_BREAK.split(text) if part.strip()]


def clean(draft: str) -> str:
    """Remove Markdown emphasis and unusual spaces and hyphens, which the model often adds."""
    text = unicodedata.normalize("NFKC", draft)
    text = re.sub(r"[‐‑‒–—−]", "-", text)
    text = re.sub(r"\*\*|__|`", "", text)
    return "\n".join(" ".join(line.split()) for line in text.splitlines() if line.strip())


# --- Figures ---

NUMBER_WORDS = {
    word: number
    for number, word in enumerate(
        "one two three four five six seven eight nine ten eleven twelve "
        "thirteen fourteen fifteen".split(),
        1,
    )
}
NUMBER = rf"(?:\d[\d,]*(?:\.\d+)?|\b(?:{'|'.join(NUMBER_WORDS)})\b)"
PERIOD = r"(?:years?|yrs?|months?|weeks?|days?)"
FIGURE = re.compile(
    rf"(?:(?P<currency>₹|\brs\.?|\binr)\s*|(?<!\w))(?P<number>{NUMBER})"
    rf"(?:[\s-]*(?P<unit>%|per\s?cent\b|{PERIOD}\b|crores?\b|cr\b|lakhs?\b|rupees\b"
    r"|hundred\b|thousand\b|million\b|billion\b)|(?P<attached>[a-z]+))?",
    re.I,
)
UNITS = {"percent": "%", "yr": "year", "cr": "crore", "rupee": "₹"}


@dataclass(frozen=True)
class Figure:
    number: Decimal
    unit: str  # "" if none was written
    position: int


def read_number(text: str) -> Decimal:
    return Decimal(NUMBER_WORDS.get(text.lower()) or text.replace(",", ""))


def read_unit(text: str) -> str:
    unit = re.sub(r"\s", "", text.lower()).removesuffix("s")
    return UNITS.get(unit, unit)


def find_figures(text: str) -> list[Figure]:
    figures = []
    for match in FIGURE.finditer(text):
        attached = (match["attached"] or "").lower()
        unit = read_unit(match["unit"] or ("" if attached in ("st", "nd", "rd", "th") else attached))
        # "one" on its own is an ordinary word.
        if match["number"].lower() in NUMBER_WORDS and not unit:
            continue
        unit = unit or ("₹" if match["currency"] else "")
        figures.append(Figure(read_number(match["number"]), unit, match.start("number")))
    return figures


def is_among(figure: Figure, known: list[Figure]) -> bool:
    """Whether the number is known, with the same unit if the draft gave one."""
    return any(
        figure.number == other.number and figure.unit in ("", other.unit) for other in known
    )


# --- Which fact each figure belongs to ---

FACT_NAMES = {
    "expense ratio": r"\bexpense ratio|\bter\b|\bannual fee",
    "stamp duty": r"\bstamp duty",
    "exit load": r"\bexit load",
    "tax": r"\btax\w*|\bstcg\b|\bltcg\b|\bcapital gains",
    "minimum SIP": r"\bsips?\b",
    "minimum lumpsum": r"\blump[\s-]?sum",
    "minimum investment": r"\bminimum (?:first |initial )?(?:investment|amount)",
    "NAV": r"\bnav\b|\bnet asset value",
    "fund size": r"\bfund size|\baum\b|\bassets under management",
    "benchmark": r"\bbenchmark",
}
FACT = re.compile(
    "|".join(f"(?P<f{i}>{pattern})" for i, pattern in enumerate(FACT_NAMES.values())), re.I
)


def find_facts(text: str) -> list[tuple[int, str]]:
    names = list(FACT_NAMES)
    return [(m.start(), names[int(m.lastgroup[1:])]) for m in FACT.finditer(text)]


def figures_by_fact(record: SchemeRecord) -> dict[str, list[Figure]]:
    facts = record.facts
    sip, lumpsum = f"₹{facts.min_sip_inr}", f"₹{facts.min_lumpsum_inr}"
    texts = {
        "expense ratio": f"{facts.expense_ratio_pct}%",
        "stamp duty": facts.stamp_duty,
        "exit load": facts.exit_load,
        "tax": facts.tax,
        "minimum SIP": sip,
        "minimum lumpsum": lumpsum,
        "minimum investment": f"{sip} {lumpsum}",
        "NAV": f"₹{facts.nav_inr} on {facts.nav_date.day} {facts.nav_date.year}",
        "fund size": f"₹{facts.fund_size_inr_crore} crore",
        "benchmark": facts.benchmark,
    }
    return {name: find_figures(text) for name, text in texts.items()}


def fact_at(position: int, text: str, facts: list[tuple[int, str]]) -> str | None:
    """The fact that something at this position is about.

    That is the last fact named before it in the sentence, or else the next one after
    it, or else the last one in an earlier sentence.
    """
    start = 0
    for match in SENTENCE_BREAK.finditer(text):
        if match.end() > position:
            end = match.start()
            break
        start = match.end()
    else:
        end = len(text)
    before = [name for at, name in facts if at <= position]
    in_sentence = [name for at, name in facts if start <= at <= position]
    after = [name for at, name in facts if position < at < end]
    if in_sentence:
        return in_sentence[-1]
    if after:
        return after[0]
    return before[-1] if before else None


# --- Rates and their conditions ---

CONDITION = re.compile(
    rf"\b(?:(?P<within>within|before|under|less than|up to)|after|over|beyond|more than|longer than|at least)"
    rf"\s+(?P<number>{NUMBER})[\s-]*(?P<period>{PERIOD})\b",
    re.I,
)
RATE = re.compile(rf"(?P<number>{NUMBER})\s*(?:%|per\s?cent\b)|\bslab\b", re.I)


def find_conditions(text: str) -> list[tuple[int, tuple]]:
    return [
        (m.start(), (bool(m["within"]), read_number(m["number"]), read_unit(m["period"])))
        for m in CONDITION.finditer(text)
    ]


def find_rates(text: str) -> list[tuple[int, Decimal | str]]:
    return [
        (m.start(), read_number(m["number"]) if m["number"] else "slab")
        for m in RATE.finditer(text)
    ]


def check_conditions(text: str, fact: str, stored: str, facts: list) -> str | None:
    """Return a problem unless every rate keeps its own condition, such as "within 1 year"."""
    if not any(name == fact for _, name in facts):
        return None
    conditions = [(at, c) for at, c in find_conditions(text) if fact_at(at, text, facts) == fact]
    rates = [(at, r) for at, r in find_rates(text) if fact_at(at, text, facts) == fact]
    problem = f"give each {fact} rate with its own condition, and add nothing to: {stored}"

    quote = stored.lower().rstrip(". ")
    start = text.lower().find(quote)
    if start >= 0:  # quoted in full, so nothing else may be claimed
        end = start + len(quote)
        return None if all(start <= at < end for at, _ in conditions + rates) else problem

    expected = {}
    for sentence in split_sentences(stored):
        its_conditions, its_rates = find_conditions(sentence), find_rates(sentence)
        if not its_conditions and not its_rates:
            continue
        if len(its_conditions) != 1 or len(its_rates) != 1:
            return f"quote the {fact} wording in full: {stored}"
        limits = [f for f in find_figures(sentence) if f.unit == "lakh"]
        expected[its_rates[0][1]] = (its_conditions[0][1], limits)
    if not expected:  # "Nil"
        denied = re.search(r"\b(nil|no|zero|not)\b", text, re.I)
        return None if denied else f"the {fact} is: {stored}"

    if not rates or len(rates) != len(conditions):
        return problem
    for (_, rate), (_, condition) in zip(rates, conditions, strict=True):
        if rate not in expected or expected[rate][0] != condition:
            return problem
        if not all(is_among(limit, find_figures(text)) for limit in expected[rate][1]):
            return problem
    return None


# --- Other checks ---

LINK = re.compile(
    r"https?:|\bwww\.|\]\(|\b[\w-]+\.(?:com|in|org|net|gov|co)\b|\bsources?\s*:|\blast updated\b", re.I
)
RISK_LEVEL = re.compile(
    r"\b(?:low to moderate|moderately high|very high|low|moderate|high)\b", re.I
)
OPINION = re.compile(
    r"\b(?:should|recommend\w*|suggest\w*|advis\w+|consider|good|great|excellent|bad|best|better"
    r"|worse|worst|ideal\w*|suitable|suits?|attractive|safe\w*|cheap\w*|expensive|affordable"
    r"|reasonabl[ey]|relatively|fairly|comparatively|competitive|low|lower|lowest|high|higher"
    r"|highest|above average|below average|guarantee\w*|promis\w+|worth\w*|popular|strong"
    r"|reliable|trust\w*|outperform\w*|beat\w*|opinion|i think|i believe)\b",
    re.I,
)
MANAGERS = re.compile(r"\bfund managers?\b|\bmanaged by\b(?! hdfc)", re.I)
CAP_FUND = re.compile(r"\bhdfc (?:large and mid|large|mid|small|multi|flexi) ?cap\b")
CODE = re.compile(r"\b(?!(?:rs|inr)\d)[a-z]+\d\w*", re.I)  # such as an ISIN


def short_name(scheme_name: str) -> str:
    return scheme_name.lower().removesuffix(" direct growth")


def add_scheme_name(text: str, record: SchemeRecord) -> str:
    """Put the scheme's name first if the draft left it out, which the model often does."""
    if not text or short_name(record.scheme_name) in text.lower().replace("-", " "):
        return text
    return f"{record.scheme_name}: {text}"


def names_other_scheme(text: str, record: SchemeRecord, context: str, sources: list[Source]) -> bool:
    text = text.lower().replace("-", " ").replace("&", "and")
    own = short_name(record.scheme_name)
    others = {
        name
        for source in sources
        if source.id != record.scheme_id
        for name in (short_name(source.scheme_name), *source.aliases)
    }
    amcs = set(re.findall(r"[a-z]\w+", text)) & OTHER_AMCS - set(re.findall(r"\w+", context.lower()))
    return (
        bool(amcs)
        or any(name in text for name in others)
        or any(name not in own for name in CAP_FUND.findall(text))
        or "regular plan" in text
        or "idcw" in text
    )


def without_risk_level(text: str, level: str) -> str:
    return re.sub(rf"\b{re.escape(level)}\b", " ", text, flags=re.I)


def validate(
    text: str, record: SchemeRecord, context: str, sources: list[Source]
) -> Rejection | None:
    """Return the first problem in a cleaned draft, or None if it can be shown."""
    if not text:
        return Rejection("empty", "it was empty or cut off. Keep it short.")
    if len(split_sentences(text)) > MAX_SENTENCES:
        return Rejection("length", f"it had more than {MAX_SENTENCES} sentences or lines.")
    if LINK.search(text):
        return Rejection("link", "it contained a link, source or update date.")
    if names_other_scheme(text, record, context, sources):
        return Rejection("scheme", f"it named a fund other than {record.scheme_name}.")

    level = record.facts.riskometer.value
    plain_context = without_risk_level(context, level).lower()
    for match in OPINION.finditer(without_risk_level(text, level)):
        if not re.search(rf"\b{re.escape(match[0].lower())}\b", plain_context):
            return Rejection("opinion", f'it used "{match[0]}". State facts only, without judging.')

    figures, known = find_figures(text), find_figures(context)
    for figure in figures:
        if not is_among(figure, known):
            return Rejection(
                "number", f"{figure.number} {figure.unit}".strip() + " is not in the context. "
                "Do not repeat figures from the question or calculate; state the rule instead.",
            )
    for code in CODE.findall(text):
        if code.lower() not in context.lower():
            return Rejection("number", f"{code} is not in the context.")

    facts, allowed = find_facts(text), figures_by_fact(record)
    for figure in figures:
        fact = fact_at(figure.position, text, facts)
        if fact and not is_among(figure, allowed[fact]):
            return Rejection(
                "wrong_fact",
                f"{figure.number} {figure.unit}".strip() + f" is not a figure for the {fact}. "
                "Write each figure after the name of its own fact.",
            )
    for fact, stored in (("exit load", record.facts.exit_load), ("tax", record.facts.tax)):
        if problem := check_conditions(text, fact, stored, facts):
            return Rejection("condition", problem)

    if re.search(r"\brisk", text, re.I):
        levels = {found.lower() for found in RISK_LEVEL.findall(text)}
        if levels != {level.lower()}:
            return Rejection("risk", f"the riskometer level is {level}.")
    if "benchmark" in text.lower() and record.facts.benchmark.lower() not in text.lower():
        return Rejection("benchmark", f"the benchmark's full name is {record.facts.benchmark}.")
    if MANAGERS.search(text):
        missing = [m for m in record.facts.fund_managers if m.lower() not in text.lower()]
        if missing:
            return Rejection("managers", f"it left out {', '.join(missing)}.")
    return None
