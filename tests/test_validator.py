import pytest

from src.config import INDEX_RECORDS_DIR
from src.ingestion.chunk import load_record, make_chunks
from src.query.validator import add_scheme_name, clean, split_sentences, validate
from src.responses import fixed_sentences
from tests.helpers import SILVER_TAX, SOURCES, make_record

NAME = "HDFC Mid Cap Fund Direct Growth"
RECORD = make_record()


def check(draft, record=RECORD):
    context = "\n".join(chunk.text for chunk in make_chunks(record))
    rejection = validate(clean(draft), record, context, SOURCES)
    return rejection and rejection.check


@pytest.mark.parametrize(
    "draft",
    [
        f"The expense ratio of {NAME} is 0.73%.",
        "HDFC Mid Cap Fund has an expense ratio of **0.73%**.",
        "The expense ratio of HDFC Mid‑Cap Fund is 0.73 percent.",
        f"The expense ratio of {NAME} is 0.73%, and stamp duty is 0.005% (from July 1st, 2020).",
        f"{NAME} has an exit load of 1% if redeemed within 1 year.",
        f"{NAME} charges an exit load of 1.0% if you redeem within one year.",
        f"The minimum SIP for {NAME} is Rs. 100. The minimum lumpsum is Rs. 5,000.",
        f"The minimum SIP for {NAME} is 100 rupees.",
        f"The riskometer level of {NAME} is Very High.",
        f"The benchmark of {NAME} is NIFTY Midcap 150 Total Return Index.",
        f"The NAV of {NAME} was ₹230.813 on 24 Dec 2026, and its fund size is ₹1,09,847.79 crore.",
        f"The fund size of {NAME} is ₹109847.79 crore.",
        f"{NAME} is managed by Chirag Setalvad and Gopal Agrawal.",
        f"For {NAME}, returns are taxed at 20% if you redeem within one year. If you redeem after "
        "one year, returns exceeding ₹1.25 lakh in a financial year are taxed at 12.5%.",
        f"LTCG on {NAME} above Rs 1.25 lakh in a financial year is taxed at 12.5% if you redeem "
        "after one year.",
        f"The ISIN of {NAME} is INF179K01XQ0.",
        f"{NAME} has an exit load of 1% if redeemed within 1 year. The expense ratio is 0.73%.",
    ],
)
def test_correct_drafts_are_accepted(draft):
    assert check(draft) is None


@pytest.mark.parametrize(
    ("draft", "reason"),
    [
        ("", "empty"),
        (f"The expense ratio of {NAME} is 0.74%.", "number"),
        (f"The expense ratio of {NAME} is .73%.", "number"),
        (f"The minimum SIP for {NAME} is ₹100k.", "number"),
        (f"The fund size of {NAME} is ₹1,09,847.79 lakh.", "number"),
        (f"{NAME} has an exit load of 1% if redeemed within 1 month.", "number"),
        (f"The ISIN of {NAME} is INF179K01XQ9.", "number"),
        (f"The expense ratio of {NAME} is 0.005%.", "wrong_fact"),
        (f"The expense ratio of {NAME} is 1%.", "wrong_fact"),
        (f"The minimum SIP for {NAME} is ₹5,000.", "wrong_fact"),
        (f"{NAME} has an exit load of 20%.", "wrong_fact"),
        (f"{NAME} has an exit load of 1%.", "condition"),
        (f"{NAME} has an exit load of 1% if redeemed after 1 year.", "condition"),
        (f"{NAME} has no exit load.", "condition"),
        (
            f"{NAME} has an exit load of 1% if redeemed within 1 year, so hold it for at least "
            "1 year.",
            "condition",
        ),
        (f"Returns from {NAME} are taxed at 20% if you redeem after one year.", "condition"),
        (f"Returns from {NAME} are taxed at 12.5% if you redeem after one year.", "condition"),
        (f"Returns from {NAME} are taxed at 20%.", "condition"),
        (f"{NAME} has a relatively low expense ratio of 0.73%.", "opinion"),
        (f"The expense ratio of {NAME} is 0.73%. You should invest.", "opinion"),
        (f"The expense ratio of {NAME} is 0.73%. Gains are guaranteed.", "opinion"),
        (f"The riskometer level of {NAME} is Moderate.", "risk"),
        (f"The riskometer level of {NAME} is stated in the context.", "risk"),
        ("The expense ratio of HDFC Small Cap Fund is 0.73%.", "scheme"),
        (f"{NAME} and HDFC Small Cap Fund charge 0.73%.", "scheme"),
        (f"{NAME}, unlike HDFC Flexi Cap Fund, charges 0.73%.", "scheme"),
        (f"{NAME}, unlike Axis funds, charges 0.73%.", "scheme"),
        (f"{NAME} is an equity scheme. It is one. It is two. It is three.", "length"),
        (f"{NAME}:\n- SIP ₹100\n- Lumpsum ₹5,000\n- NAV ₹230.813", "length"),
        (f"The expense ratio of {NAME} is 0.73%. See https://example.com.", "link"),
        (f"The expense ratio of {NAME} is 0.73%. See groww.in for more.", "link"),
        (f"The expense ratio of {NAME} is 0.73%. Last updated today.", "link"),
        (f"The benchmark of {NAME} is NIFTY 150.", "benchmark"),
        (f"{NAME} is managed by Chirag Setalvad.", "managers"),
    ],
)
def test_bad_drafts_are_rejected(draft, reason):
    assert check(draft) == reason


def test_missing_scheme_name_is_added():
    assert add_scheme_name("The NAV was ₹230.813.", RECORD) == f"{NAME}: The NAV was ₹230.813."
    for text in ("", "HDFC Mid-Cap Fund has a NAV of ₹230.813."):
        assert add_scheme_name(text, RECORD) == text


def test_slab_tax_keeps_its_condition():
    record = make_record("hdfc-silver-etf-fof", tax=SILVER_TAX)
    name = record.scheme_name

    assert check(f"{name}: {SILVER_TAX}", record) is None
    swapped = f"Returns from {name} are taxed as per your slab if you redeem after two years."
    assert check(swapped, record) == "condition"


def test_nil_exit_load():
    record = make_record(exit_load="Nil")

    assert check(f"{NAME} has no exit load.", record) is None
    assert check(f"{NAME} has an exit load.", record) == "condition"
    assert check(f"{NAME} has an exit load of 3% within 1 year.", record) == "number"


def test_exit_load_with_several_parts_must_be_quoted():
    stored = "Exit load for units in excess of 10% of the investment, 1% if redeemed within 1 year."
    record = make_record(exit_load=stored)

    assert check(f"{NAME} has an exit load of 1% if redeemed within 1 year.", record) == "condition"
    assert check(f"For {NAME}: {stored}", record) is None


@pytest.mark.parametrize(
    ("text", "count"),
    [
        ("It is 0.73%. The SIP is Rs. 100.", 2),
        ("It costs Rs. 1.25 lakh i.e. more, says HDFC Ltd. today.", 1),
        ("One.Two. Three!", 3),
        ("One\nTwo", 2),
    ],
)
def test_sentence_counting(text, count):
    assert len(split_sentences(text)) == count


@pytest.mark.skipif(not INDEX_RECORDS_DIR.exists(), reason="no index has been built")
@pytest.mark.parametrize("source", SOURCES, ids=lambda s: s.id)
def test_fixed_sentences_for_the_real_data_pass_every_check(source):
    record = load_record(source, INDEX_RECORDS_DIR)
    sentences = fixed_sentences(record)

    assert len(sentences) >= 7
    for topic, text in sentences.items():
        assert check(text, record) is None, topic
