"""Find which covered scheme a question is about.

A wrong match gives a wrong answer, so a name must fit exactly after fixing small
typos. A name that is merely close, such as HDFC Flexi Cap, is not covered.
"""

import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum

from src.config import Source


class Status(StrEnum):
    MATCHED = "matched"  # schemes holds the one match
    AMBIGUOUS = "ambiguous"  # schemes holds the possible matches
    NOT_NAMED = "not_named"
    SEVERAL = "several"
    NOT_COVERED = "not_covered"
    OTHER_PLAN = "other_plan"  # a Regular plan or IDCW option


@dataclass(frozen=True)
class Resolution:
    status: Status
    schemes: tuple[Source, ...] = ()


KNOWN_AMC_WORDS = ("hdfc",)
CAP_TYPES = ("large", "mid", "small", "multi", "flexi")
METALS = ("silver", "gold")
# Fund houses not covered. Without these, "Axis small cap" would suggest HDFC Small Cap.
OTHER_AMCS = {
    "axis", "navi", "invesco", "union", "edelweiss",
    "sbi", "icici", "nippon", "kotak", "aditya", "birla", "uti", "dsp", "mirae", "parag", "ppfas",
    "quant", "tata", "motilal", "canara", "franklin", "templeton", "bandhan", "idfc", "sundaram",
    "hsbc", "pgim", "baroda", "mahindra", "lic", "zerodha", "samco", "helios", "whiteoak", "jm",
    "iti", "quantum", "bajaj", "shriram", "taurus", "jio", "jioblackrock", "360", "nj", "unifi",
}  # fmt: skip
# Words that, straight after an AMC, begin the name of a fund not listed here.
OTHER_FUND_WORDS = {
    "advantage", "aggressive", "arbitrage", "balanced", "banking", "bluechip", "bond", "business",
    "children", "childrens", "conservative", "consumption", "contra", "corporate", "credit", "debt",
    "defence", "dividend", "dynamic", "elss", "equity", "floating", "focused", "focussed", "gilt",
    "global", "growth", "housing", "hybrid", "income", "index", "infrastructure", "innovation",
    "liquid", "manufacturing", "momentum", "money", "nasdaq", "nifty", "opportunities", "overnight",
    "pharma", "quant", "retirement", "sensex", "short", "technology", "top", "transportation",
    "ultra", "value",
}  # fmt: skip
# Words that, straight after a covered name, make it a different fund.
NAME_EXTENSIONS = {"opportunities", "index", "etf", "momentum", "quality"}

OTHER_PLAN = re.compile(
    r"\bregular (plan|growth|option|fund|scheme|mutual|direct)\b|\bidcw\b"
    r"|\b(cap|fund|fof|the|in|for|of) regular\b(?! (sip|invest|income|basis|interval))"
    r"|\bdividend (option|plan|payout|reinvest\w*)\b|\bpayout option\b"
)
# "the Nifty Midcap 150" is a benchmark, not a scheme.
INDEX_NAME = re.compile(r"\b(nifty|bse|nse|s&p)( [a-z]+){0,3}( \d+)+")


def typo_distance(a: str, b: str) -> int:
    """Edits needed to turn a into b, counting two swapped letters as one."""
    rows = [list(range(len(b) + 1))]
    for i in range(1, len(a) + 1):
        row = [i]
        for j in range(1, len(b) + 1):
            cost = min(rows[-1][j] + 1, row[-1] + 1, rows[-1][j - 1] + (a[i - 1] != b[j - 1]))
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                cost = min(cost, rows[-2][j - 2] + 1)
            row.append(cost)
        rows.append(row)
    return rows[-1][-1]


def fix_cap_type(word: str) -> str:
    """Correct the word before "cap", only if a single type is one typo away."""
    if word in CAP_TYPES or len(word) < 2:
        return word
    close = [cap for cap in CAP_TYPES if typo_distance(word, cap) <= 1]
    return close[0] if len(close) == 1 else word


class Resolver:
    def __init__(self, sources: list[Source]):
        self.sources = sources
        self._amc_of = {source.id: source.amc.lower().split()[0] for source in sources}
        self._amcs = set(self._amc_of.values())
        self._kinds = {}
        self._names = []  # (words, source), longest first
        for source in sources:
            words = self._words(source.scheme_name.lower().removesuffix(" direct growth"))
            self._kinds[source.id] = next(w for w in words if w in (*CAP_TYPES, *METALS))
            names = {tuple(self._words(alias)) for alias in source.aliases} | {tuple(words)}
            self._names += [(name, source) for name in names]
        self._names.sort(key=lambda item: -len(item[0]))

    def resolve(self, question: str) -> Resolution:
        words = self._words(question)
        text = " ".join(words)
        if OTHER_PLAN.search(text) or text.endswith(" regular"):
            return Resolution(Status.OTHER_PLAN)

        matched, extended, rest = self._take_names(words)
        rest = INDEX_NAME.sub("|", " ".join(rest)).split() if matched else rest
        amcs = [w for w in dict.fromkeys(rest) if w in self._amcs]
        others = [w for w in rest if w in OTHER_AMCS]
        kinds = self._find_kinds(rest)

        if matched:
            leftover = kinds or others or extended or {*amcs} - {self._amc_of[s.id] for s in matched}
            if len(matched) > 1 or leftover:
                return Resolution(Status.SEVERAL)
            return Resolution(Status.MATCHED, tuple(matched))
        if extended or (others and not amcs):
            return Resolution(Status.NOT_COVERED)
        if len(amcs) + bool(others) > 1:
            return Resolution(Status.SEVERAL)
        if amcs and self._names_other_fund(rest, amcs[0]):
            return Resolution(Status.NOT_COVERED)
        if not amcs and not kinds:
            return Resolution(Status.NOT_NAMED)
        if amcs and len(kinds) > 1:
            return Resolution(Status.SEVERAL)

        possible = tuple(
            source
            for source in self.sources
            if (not amcs or self._amc_of[source.id] == amcs[0])
            and (not kinds or self._kinds[source.id] in kinds)
        )
        if not possible:
            return Resolution(Status.NOT_COVERED)
        # An AMC and a cap type identify a fund. "HDFC silver" does not: it could be the ETF.
        if amcs and kinds and len(possible) == 1 and not kinds & set(METALS):
            return Resolution(Status.MATCHED, possible)
        return Resolution(Status.AMBIGUOUS, possible)

    def _words(self, text: str) -> list[str]:
        """Split into lowercase words, fixing typos and joined words such as "midcap"."""
        text = unicodedata.normalize("NFKC", text).lower().replace("’", "'")
        text = re.sub(r"'s\b", "", text)
        text = re.sub(r"\bfund[\s-]of[\s-]funds?\b", "fof", text)
        words = []
        for word in re.findall(r"₹?[\w&]+", text):
            for amc in self._amcs:  # "hdfcmidcap"
                if word.startswith(amc) and word.endswith("cap"):
                    words.append(amc)
                    word = word.removeprefix(amc)
            if word.endswith("cap") and len(word) > 4:
                words += [word.removesuffix("cap"), "cap"]
            else:
                words.append(self._fix_amc(word))
        for i in range(1, len(words)):
            if words[i] == "cap":
                words[i - 1] = fix_cap_type(words[i - 1])
        text = " ".join(words)
        # One category, not two: "Large and Mid Cap", "Large & Midcap", "Large-Mid Cap".
        text = re.sub(r"\blarge (and |& )?mid\b", "largemid", text)
        return text.split()

    def _fix_amc(self, word: str) -> str:
        """Short names must have the same letters, as "onion" is one typo from "union"."""
        if word in self._amcs or word in OTHER_AMCS:
            return word
        for amc in self._amcs:
            distance = typo_distance(word, amc)
            if len(amc) >= 9 and distance <= 2 or len(amc) >= 7 and distance <= 1:
                return amc
            if distance == 1 and sorted(word) == sorted(amc):
                return amc
        return word

    def _take_names(self, words: list[str]) -> tuple[list[Source], bool, list[str]]:
        """Remove full names, returning the schemes, whether any was extended, and the rest."""
        matched, extended, rest = {}, False, []
        i = 0
        while i < len(words):
            for name, source in self._names:
                if tuple(words[i : i + len(name)]) == name:
                    i += len(name)
                    following = [*words[i : i + 2], "", ""]
                    if following[0] in NAME_EXTENSIONS or (
                        following[0].isdigit() and following[1] in NAME_EXTENSIONS
                    ):
                        extended = True
                        i += 1
                    else:
                        matched[source.id] = source
                    rest.append("|")  # keeps the words either side apart
                    break
            else:
                rest.append(words[i])
                i += 1
        return list(matched.values()), extended, rest

    def _find_kinds(self, words: list[str]) -> set[str]:
        """Fund types mentioned: "small cap", "HDFC small" or "silver"."""
        kinds = set()
        for i, word in enumerate(words):
            after = words[i + 1] if i + 1 < len(words) else ""
            before = words[i - 1] if i else ""
            is_type = word in CAP_TYPES or word == "largemid"
            if word in METALS or is_type and (after == "cap" or before in self._amcs):
                kinds.add(word)
            elif is_type and after in ("and", "or", "&") and "cap" in words[i + 2 : i + 4]:
                kinds.add(word)  # "small and mid cap"
        return kinds

    def _names_other_fund(self, words: list[str], amc: str) -> bool:
        after = words[words.index(amc) + 1 :]
        while after and after[0] in ("mutual", "fund", "india", "amc"):
            after = after[1:]
        if not after:
            return False
        return after[0] in OTHER_FUND_WORDS or after[:2] == ["multi", "asset"]
