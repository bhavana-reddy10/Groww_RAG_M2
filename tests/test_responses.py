import re
from datetime import date

import pytest
import yaml
from pydantic import ValidationError

from src.config import LINKS_PATH, Link, load_links, load_sources
from src.query.intent import Classification, Intent, Reason
from src.query.resolver import Resolution, Status
from src.query.validator import split_sentences
from src.responses import ASK_SEPARATELY, Responder, fixed_sentences
from tests.helpers import make_record

SOURCES = load_sources()
LINKS = load_links(SOURCES)
RESPONDER = Responder(LINKS, SOURCES)


def every_response():
    yield RESPONDER.pii_notice()
    yield RESPONDER.not_found()
    for reason in Reason:
        yield RESPONDER.for_intent(Classification(Intent.KNOWN_GAP, reason))
    for intent in (Intent.ADVISORY, Intent.OUT_OF_SCOPE, Intent.UNCLEAR):
        yield RESPONDER.for_intent(Classification(intent))
    for status in set(Status) - {Status.MATCHED, Status.AMBIGUOUS}:
        yield RESPONDER.for_unresolved_scheme(Resolution(status))
    for schemes in (SOURCES[:1], SOURCES[:5]):
        yield RESPONDER.for_unresolved_scheme(Resolution(Status.AMBIGUOUS, tuple(schemes)))
    yield from map(RESPONDER.performance, SOURCES)
    for topic in fixed_sentences(make_record()):
        yield RESPONDER.fixed_answer([topic], make_record())


@pytest.mark.parametrize("response", list(every_response()), ids=lambda r: r.text[:40])
def test_format_rules(response):
    assert len(re.findall(r"[.?!](?=\s|$)", response.text)) <= 3
    assert "http" not in response.text
    printed = str(response)
    assert printed.count("https://") == 1
    assert re.search(r"\nLast updated from sources: \d{1,2} \w{3} \d{4}$", printed)


def test_long_exit_load_keeps_every_condition():
    parts = ["2% within 30 days", "1% within 1 year", "0.5% within 2 years", "Nil after that"]
    record = make_record(exit_load=". ".join(parts) + ".")
    text = RESPONDER.fixed_answer(["exit_load", "costs"], record).text
    assert len(split_sentences(text)) == 2 and text.endswith(ASK_SEPARATELY)
    assert all(part in text for part in parts)


def test_nil_exit_load_is_stated():
    text = RESPONDER.fixed_answer(["exit_load"], make_record(exit_load="Nil")).text
    assert text == "HDFC Mid Cap Fund Direct Growth has no exit load."


def test_refusal_links_to_sebi():
    response = RESPONDER.for_intent(Classification(Intent.ADVISORY))
    assert response.source_url == LINKS.education.sebi.url


def test_ambiguous_reply_lists_only_the_possible_schemes():
    text = RESPONDER.for_unresolved_scheme(Resolution(Status.AMBIGUOUS, tuple(SOURCES[:2]))).text
    assert SOURCES[1].scheme_name.removesuffix(" Direct Growth") in text
    assert SOURCES[2].scheme_name.removesuffix(" Direct Growth") not in text


def responder_with_link(verified_on):
    link = Link(url="https://amc.example/factsheets", verified_on=verified_on)
    factsheets = LINKS.factsheets | {SOURCES[0].amc: link}
    return Responder(LINKS.model_copy(update={"factsheets": factsheets}), SOURCES), link


def test_performance_links_to_a_verified_factsheet():
    responder, link = responder_with_link(date(2026, 12, 1))
    response = responder.performance(SOURCES[0])
    assert (response.source_url, response.updated_on) == (link.url, link.verified_on)


def test_unverified_factsheet_link_is_not_shown():
    responder, link = responder_with_link(None)
    response = responder.performance(SOURCES[0])
    assert response.source_url == LINKS.education.amfi.url
    assert link.url not in str(response)


def write_links(tmp_path, change):
    data = yaml.safe_load(LINKS_PATH.read_text(encoding="utf-8"))
    change(data)
    path = tmp_path / "links.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def test_missing_factsheet_link_is_rejected(tmp_path):
    path = write_links(tmp_path, lambda data: data["factsheets"].pop("HDFC"))
    with pytest.raises(ValueError, match="no factsheet link for: HDFC"):
        load_links(SOURCES, path)


def test_education_links_must_be_verified(tmp_path):
    path = write_links(tmp_path, lambda data: data["education"]["sebi"].update(verified_on=None))
    with pytest.raises(ValidationError, match="verified_on"):
        load_links(SOURCES, path)
