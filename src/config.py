"""Load and validate the project settings and source list."""

import os
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Annotated

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, model_validator

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SETTINGS_PATH = PROJECT_ROOT / "config" / "settings.yaml"
SOURCES_PATH = PROJECT_ROOT / "config" / "sources.yaml"
LINKS_PATH = PROJECT_ROOT / "config" / "links.yaml"
DATA_DIR = PROJECT_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
CHUNKS_PATH = DATA_DIR / "chunks" / "chunks.jsonl"
INDEX_DIR = DATA_DIR / "index"
INDEX_RECORDS_DIR = INDEX_DIR / "records"  # the processed records the index was built from
ENV_PATH = PROJECT_ROOT / ".env"

NonEmptyStr = Annotated[str, Field(min_length=1)]


class Settings(BaseModel):
    """Values from config/settings.yaml. Missing or unknown keys are errors."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    embedding_model: NonEmptyStr
    embedding_revision: str = Field(pattern=r"^[0-9a-f]{40}$")  # a commit, not a branch
    top_k: int = Field(ge=1)
    score_threshold: float = Field(ge=0, le=1)
    keyword_boost: float = Field(ge=0, le=1)
    llm_model: NonEmptyStr
    llm_timeout_seconds: float = Field(gt=0, allow_inf_nan=False)
    llm_max_output_tokens: int = Field(ge=1)
    request_delay_seconds: float = Field(gt=0, allow_inf_nan=False)
    max_question_chars: int = Field(ge=1)
    staleness_limit_days: int = Field(ge=1)


class Source(BaseModel):
    """One scheme page from config/sources.yaml."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    # The ID is used in file names, so its characters are restricted.
    id: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    amc: NonEmptyStr
    scheme_name: NonEmptyStr
    url: str = Field(pattern=r"^https://groww\.in/mutual-funds/[a-z0-9]+(-[a-z0-9]+)*$")
    aliases: list[NonEmptyStr] = Field(min_length=1)


class SourceList(BaseModel):
    sources: list[Source] = Field(min_length=1)

    @model_validator(mode="after")
    def reject_duplicates(self):
        aliases = [a.lower() for s in self.sources for a in s.aliases]
        for label, values in {
            "id": [s.id for s in self.sources],
            "url": [s.url for s in self.sources],
            "alias": aliases,
        }.items():
            repeated = [v for v, count in Counter(values).items() if count > 1]
            if repeated:
                raise ValueError(f"duplicate {label}: {', '.join(repeated)}")
        return self


class Link(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    url: str = Field(pattern=r"^https://[^\s/]+(/\S*)?$")
    verified_on: date | None  # None until someone has opened it in a browser


class VerifiedLink(Link):
    verified_on: date


class EducationLinks(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    amfi: VerifiedLink
    sebi: VerifiedLink


class Links(BaseModel):
    """Values from config/links.yaml."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    education: EducationLinks
    factsheets: dict[str, Link]  # by AMC


def load_settings(path: Path = SETTINGS_PATH) -> Settings:
    """Read the settings file, raising ValidationError if it is invalid."""
    return Settings.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def load_sources(path: Path = SOURCES_PATH) -> list[Source]:
    """Read the source list, raising ValidationError if it is invalid."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return SourceList(sources=data).sources


def load_links(sources: list[Source], path: Path = LINKS_PATH) -> Links:
    """Read the link list, raising ValueError unless every AMC has a factsheet link."""
    links = Links.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    missing = {source.amc for source in sources} - links.factsheets.keys()
    if missing:
        raise ValueError(f"no factsheet link for: {', '.join(sorted(missing))}")
    return links


def load_passcode() -> str:
    """Read APP_PASSCODE from the environment or .env. Empty means the app is open to all."""
    load_dotenv(ENV_PATH)
    return os.environ.get("APP_PASSCODE", "").strip()
