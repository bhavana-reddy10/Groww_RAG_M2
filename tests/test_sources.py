import pytest
import yaml
from pydantic import ValidationError

from src.config import load_sources

SOURCE = {
    "id": "a-fund",
    "amc": "A",
    "scheme_name": "A Fund Direct Growth",
    "url": "https://groww.in/mutual-funds/a-fund-direct-growth",
    "aliases": ["a fund"],
}
OTHER = {
    "id": "b-fund",
    "amc": "B",
    "scheme_name": "B Fund Direct Growth",
    "url": "https://groww.in/mutual-funds/b-fund-direct-growth",
    "aliases": ["b fund"],
}


def load(tmp_path, *sources):
    path = tmp_path / "sources.yaml"
    path.write_text(yaml.safe_dump(list(sources)), encoding="utf-8")
    return load_sources(path)


def test_project_sources_load():
    sources = {source.id: source for source in load_sources()}

    assert len(sources) == 5
    assert {source.amc for source in sources.values()} == {"HDFC"}
    assert "hdfc midcap" in sources["hdfc-mid-cap"].aliases


@pytest.mark.parametrize("key", ["id", "url", "aliases"])
def test_duplicates_are_rejected(tmp_path, key):
    with pytest.raises(ValidationError, match="duplicate"):
        load(tmp_path, SOURCE, OTHER | {key: SOURCE[key]})


@pytest.mark.parametrize(
    "url",
    [
        "http://groww.in/mutual-funds/a-fund",
        "https://groww.in/v1/api/a-fund",
        "https://groww.in.example.com/mutual-funds/a-fund",
        "https://groww.in/mutual-funds/../v1/api/a-fund",
        "https://groww.in/mutual-funds/",
    ],
)
def test_urls_outside_the_allowlist_are_rejected(tmp_path, url):
    with pytest.raises(ValidationError, match="url"):
        load(tmp_path, SOURCE | {"url": url})


def test_id_cannot_escape_the_data_folder(tmp_path):
    with pytest.raises(ValidationError, match="id"):
        load(tmp_path, SOURCE | {"id": "../a-fund"})
