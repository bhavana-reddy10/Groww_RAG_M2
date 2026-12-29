import pytest

from src.config import load_sources
from src.query.resolver import Resolver, Status

SOURCES = load_sources()
RESOLVER = Resolver(SOURCES)


@pytest.mark.parametrize("source", SOURCES, ids=lambda s: s.id)
def test_every_name_and_alias_matches_its_own_scheme(source):
    for name in (source.scheme_name, *source.aliases):
        result = RESOLVER.resolve(f"What is the exit load of {name}?")
        assert (result.status, result.schemes) == (Status.MATCHED, (source,)), name


@pytest.mark.parametrize(
    ("question", "scheme_id"),
    [
        ("hdfc midcap ter", "hdfc-mid-cap"),
        ("HDFC Mid-Cap nav", "hdfc-mid-cap"),
        ("hdfcmidcap nav", "hdfc-mid-cap"),
        ("hfdc mid cap nav", "hdfc-mid-cap"),
        ("HDFC's mid cap fund", "hdfc-mid-cap"),
        ("HDFC mutli cap exit load", "hdfc-multi-cap"),
        ("HDFC Multi Cap exit load", "hdfc-multi-cap"),
        ("hfdc smallcap nav", "hdfc-small-cap"),
        ("hdfc small expense ratio", "hdfc-small-cap"),
        ("TER of the small cap fund of HDFC", "hdfc-small-cap"),
        ("HDFC silver fund of fund tax", "hdfc-silver-etf-fof"),
        ("HDFC mid cap short term capital gains tax", "hdfc-mid-cap"),
        ("Is the benchmark of HDFC Mid Cap the Nifty Midcap 150?", "hdfc-mid-cap"),
    ],
)
def test_variations_match(question, scheme_id):
    result = RESOLVER.resolve(question)
    assert result.status == Status.MATCHED
    assert [s.id for s in result.schemes] == [scheme_id]


@pytest.mark.parametrize(
    ("question", "scheme_ids"),
    [
        ("Small cap exit load", {"hdfc-small-cap"}),
        ("HDFC Silver ETF expense ratio", {"hdfc-silver-etf-fof"}),
        ("large cap fund expense ratio", {"hdfc-large-cap"}),
    ],
)
def test_unclear_names_are_ambiguous(question, scheme_ids):
    result = RESOLVER.resolve(question)
    assert result.status == Status.AMBIGUOUS
    assert {s.id for s in result.schemes} == scheme_ids


@pytest.mark.parametrize("question", ["HDFC expense ratio", "hdfc benchmark index"])
def test_amc_alone_offers_all_its_schemes(question):
    result = RESOLVER.resolve(question)
    assert result.status == Status.AMBIGUOUS
    assert [s.amc for s in result.schemes] == ["HDFC"] * 5


@pytest.mark.parametrize(
    ("question", "status"),
    [
        ("What is the exit load?", Status.NOT_NAMED),
        ("And its exit load?", Status.NOT_NAMED),
        ("HDFC Flexi Cap exit load", Status.NOT_COVERED),
        ("Flexi cap minimum SIP", Status.NOT_COVERED),
        ("Axis Mid Cap exit load", Status.NOT_COVERED),
        ("Axis Small Cap exit load", Status.NOT_COVERED),
        ("navi expense ratio", Status.NOT_COVERED),
        ("Invesco India Flexi Cap nav", Status.NOT_COVERED),
        ("Union Equity Fund benchmark", Status.NOT_COVERED),
        ("Edelweiss smallcap minimum SIP", Status.NOT_COVERED),
        ("HDFC Large and Mid Cap Fund", Status.NOT_COVERED),
        ("HDFC Large & Midcap exit load", Status.NOT_COVERED),
        ("HDFC Mid Cap Opportunities Fund", Status.NOT_COVERED),
        ("HDFC smallcap 250 index fund ter", Status.NOT_COVERED),
        ("HDFC Balanced Advantage Fund exit load", Status.NOT_COVERED),
        ("HDFC Multi Asset Fund exit load", Status.NOT_COVERED),
        ("HDFC gold etf fof nav", Status.NOT_COVERED),
        ("SBI small cap exit load", Status.NOT_COVERED),
        ("HDFC mid cap regular plan expense ratio", Status.OTHER_PLAN),
        ("HDFC small cap IDCW exit load", Status.OTHER_PLAN),
        ("HDFC mid cap and axis small cap exit load", Status.SEVERAL),
        ("HDFC mid cap or multi cap", Status.SEVERAL),
        ("HDFC mid and small cap exit load", Status.SEVERAL),
        ("HDFC mid cap vs HDFC flexi cap", Status.SEVERAL),
        ("HDFC mid cap vs SBI midcap", Status.SEVERAL),
    ],
)
def test_no_scheme_is_returned_unless_clear(question, status):
    result = RESOLVER.resolve(question)
    assert (result.status, result.schemes) == (status, ())
