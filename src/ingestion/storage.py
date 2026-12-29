"""Save and load raw pages, so later steps can run without refetching."""

import hashlib
from datetime import datetime
from pathlib import Path

from pydantic import AwareDatetime, BaseModel, ValidationError

from src.config import RAW_DIR, Source
from src.ingestion.errors import IngestionError


class RawMetadata(BaseModel):
    scheme_id: str
    url: str
    fetched_at: AwareDatetime
    status: int
    sha256: str


class RawPage(BaseModel):
    metadata: RawMetadata
    content: bytes


def make_raw_page(source: Source, content: bytes, status: int, fetched_at: datetime) -> RawPage:
    return RawPage(
        metadata=RawMetadata(
            scheme_id=source.id,
            url=source.url,
            fetched_at=fetched_at,
            status=status,
            sha256=hashlib.sha256(content).hexdigest(),
        ),
        content=content,
    )


def save_raw_page(page: RawPage, raw_dir: Path = RAW_DIR) -> None:
    raw_dir.mkdir(parents=True, exist_ok=True)
    scheme_id = page.metadata.scheme_id
    (raw_dir / f"{scheme_id}.html").write_bytes(page.content)
    (raw_dir / f"{scheme_id}.meta.json").write_text(
        page.metadata.model_dump_json(indent=2) + "\n", encoding="utf-8"
    )


def load_raw_page(source: Source, raw_dir: Path = RAW_DIR) -> RawPage:
    """Load a saved page, checking that it is complete and for this source."""
    try:
        content = (raw_dir / f"{source.id}.html").read_bytes()
        metadata = RawMetadata.model_validate_json(
            (raw_dir / f"{source.id}.meta.json").read_text(encoding="utf-8")
        )
    except FileNotFoundError as error:
        raise IngestionError(
            f"{source.id}: {Path(error.filename).name} not found; "
            "run python -m src.ingestion.fetch"
        ) from error
    except ValidationError as error:
        raise IngestionError(f"{source.id}: invalid raw metadata: {error}") from error

    if metadata.url != source.url or metadata.scheme_id != source.id:
        raise IngestionError(f"{source.id}: saved page is for {metadata.url}; refetch it")
    if hashlib.sha256(content).hexdigest() != metadata.sha256:
        raise IngestionError(f"{source.id}: saved page does not match its hash; refetch it")
    return RawPage(metadata=metadata, content=content)
