"""Detect personal data, so that such questions can be discarded before anything else.

This leans towards blocking: a harmless question can be retyped, but personal data
that slips through cannot be taken back. Known limits: names and postal addresses
are not detected, nor is data disguised with look-alike letters.
"""

import re
import unicodedata

DIGIT_WORDS = {
    "zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
}  # fmt: skip
DIGIT_WORD = "|".join(DIGIT_WORDS)
SPOKEN_NUMBER = re.compile(rf"\b(?:(?:{DIGIT_WORD}|double|triple|\d)\b[\s,.-]*){{4,}}", re.I)
SPOKEN_PART = re.compile(rf"\b(?:(double|triple)[\s-]+)?({DIGIT_WORD}|\d)\b", re.I)

EMAIL = re.compile(  # also matches UPI IDs, such as name@bank
    r"[\w.+-]+\s?@\s?[\w-]+"
    r"|[\w.+-]+\s*[\[(]?\s*\bat\b\s*[\])]?\s*[\w-]+\s*[\[(]?\s*\bdot\b\s*[\])]?\s*(com|in|org|net|co)\b",
    re.I,
)

PAN = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{5}\d{4}[A-Za-z](?![A-Za-z0-9])")
# With separators, "since 2020 a" would match, so require capitals or the word PAN.
SPACED_PAN = re.compile(r"\b[A-Z]{5}[\s./_-]+\d{4}[\s./_-]*[A-Z]\b|\b[A-Z]{5}\d{4}[\s./_-]+[A-Z]\b")
NAMED_PAN = re.compile(r"\bpan\b.{0,25}?\b[a-z]{5}[\s./_-]*\d{4}[\s./_-]*[a-z]\b", re.I)

SEPARATOR = r"[\s()./_-]"
NUMBER = re.compile(rf"\d(?:{SEPARATOR}*\d)*")
LONG_NUMBER = 9  # digits: phone numbers have 10, Aadhaar 12, bank accounts 9 to 18

DATE = re.compile(
    r"(?<![\d/.-])(?:[0-3]?\d([/.-])[01]?\d\1(?:19|20)\d\d|(?:19|20)\d\d([/.-])[01]?\d\2[0-3]?\d)"
    r"(?![/.-]?\d)"
)
AMOUNT = re.compile(
    r"(?:₹|\brs\b\.?|\binr\b|\brupees\b)\s*(\d[\d,]*)(?:\.\d+)?"
    r"|(?<![\d,])(\d[\d,]*)(?:\.\d+)?\s*"
    r"(?:₹|(?:rs|inr|rupees|lakhs?|crores?|cr)\b)(?!\.?\s*\d)",
    re.I,
)

SECRET = r"(?:otp|one[\s-]time[\s-]pass(?:word|code)|(?:verification|security) code|m?pin|cvv|passcode|password)"
SECRET_NUMBER = re.compile(
    rf"\b{SECRET}\b[^?\n]{{0,25}}?(?<!\d)\d(?:[\s-]?\d){{3,7}}(?!\d)"
    rf"|(?<!\d)\d(?:[\s-]?\d){{3,7}}\b[^?\n\d]{{0,20}}\b{SECRET}\b",
    re.I,
)
IDENTIFIER = (
    r"(?:a/c|acc(?:oun)?t|acc|folio|aa?dh?aa?r|phone|mobile|whatsapp|contact|cell"
    r"|(?:debit|credit) card|demat|(?:client|customer|user|dp) id)"
)
IDENTIFIER_NUMBER = re.compile(
    rf"\b{IDENTIFIER}\b[\s:#.=-]*(?:(?:no|nos|num|number|is|id|(?:ending|ends)(?: in| with)?)\b[\s:#.=-]*)"
    rf"{{0,4}}[x*\s-]*\d(?:{SEPARATOR}*\d){{3,}}"
    rf"|\d(?:{SEPARATOR}*\d){{3,}}\s+(?:is|was)\s+(?:my|the|his|her|our)\s+(?:\w+\s+)?{IDENTIFIER}\b",
    re.I,
)


def normalise(text: str) -> str:
    """Undo common ways of splitting or disguising digits and letters."""
    text = unicodedata.normalize("NFKC", text)
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")  # invisible characters
    text = "".join(str(unicodedata.digit(c, c)) for c in text)  # digits in other scripts
    text = re.sub(r"[‐‑‒–—−]", "-", text)
    text = SPOKEN_NUMBER.sub(join_spoken_digits, text)
    # Join characters typed one at a time: "A B C D E 1 2 3 4 F".
    return re.sub(r"(?<=\b\w)[\s._-]+(?=\w\b)", "", text)


def join_spoken_digits(match: re.Match) -> str:
    repeats = {"double": 2, "triple": 3}
    digits = "".join(
        DIGIT_WORDS.get(part[2].lower(), part[2]) * repeats.get((part[1] or "").lower(), 1)
        for part in SPOKEN_PART.finditer(match[0])
    )
    return f" {digits} "


def hide_amount(match: re.Match) -> str:
    """Remove an amount of money, unless it is long enough to be a phone number."""
    number = match[1] or match[2]
    grouped = re.fullmatch(r"\d{1,3}(,\d{2,3})+", number)
    return " amount " if grouped or len(number) <= LONG_NUMBER else match[0]


def has_long_number(text: str) -> bool:
    text = AMOUNT.sub(hide_amount, DATE.sub(" date ", text))
    text = re.sub(r"(?<=\d{4}),(?=\d{4})", " ", text)  # commas in amounts group 2 or 3 digits
    return any(
        len(re.sub(r"\D", "", number)) >= LONG_NUMBER
        for number in NUMBER.findall(text)
        if not re.fullmatch(r"\d+\.\d{1,2}", number)  # an ordinary decimal
    )


def contains_pii(text: str) -> bool:
    """Whether the text holds a PAN, Aadhaar, account, phone, email or OTP."""
    text = normalise(text)
    patterns = (EMAIL, PAN, SPACED_PAN, NAMED_PAN, SECRET_NUMBER, IDENTIFIER_NUMBER)
    return any(pattern.search(text) for pattern in patterns) or has_long_number(text)
