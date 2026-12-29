"""Build the search index from start to finish: python -m src.ingestion.build

Add --skip-fetch to reuse the saved pages in data/raw.
"""

import argparse
import os
import shutil
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from src.config import DATA_DIR, Settings, Source, load_settings, load_sources
from src.ingestion.chunk import chunk_all, summarise
from src.ingestion.embed import Embedder
from src.ingestion.errors import IngestionError
from src.ingestion.fetch import fetch_all, make_client
from src.ingestion.parse import parse_all
from src.ingestion.storage import load_raw_page
from src.vector_store import IndexUnavailableError, Manifest, VectorStore


@contextmanager
def build_lock(path: Path) -> Iterator[None]:
    """Allow one build at a time. The system frees the lock even after a crash."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as file:
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise IngestionError("another build is already running") from error
        yield


def recover(live: Path, temporary: Path, backup: Path) -> None:
    """Clean up after an interrupted build, restoring the old index if needed."""
    if backup.exists() and not live.exists():
        backup.replace(live)
    for leftover in (temporary, backup):
        if leftover.exists():
            shutil.rmtree(leftover)


def publish(live: Path, temporary: Path, backup: Path) -> None:
    """Swap in the new index, putting the old one back if that fails."""
    if live.exists():
        live.replace(backup)
    try:
        temporary.replace(live)
    except OSError:
        if backup.exists():
            backup.replace(live)
        raise
    shutil.rmtree(backup, ignore_errors=True)  # the next build removes any remains


def build(
    sources: list[Source],
    settings: Settings,
    fetch: bool = True,
    data_dir: Path = DATA_DIR,
    make_embedder: Callable[[str, str], Embedder] = Embedder,
) -> VectorStore:
    """Run every stage. The live index changes only if all of them succeed."""
    raw_dir, processed_dir = data_dir / "raw", data_dir / "processed"
    folders = (data_dir / "index", data_dir / "index.tmp", data_dir / "index.old")
    live, temporary, _ = folders

    with build_lock(data_dir / "build.lock"):
        recover(*folders)
        if fetch:
            with make_client() as client:
                fetch_all(client, sources, settings.request_delay_seconds, raw_dir)
        parse_all(sources, raw_dir, processed_dir)

        embedder = make_embedder(settings.embedding_model, settings.embedding_revision)
        chunks = chunk_all(
            sources,
            embedder.count_tokens,
            embedder.max_tokens,
            processed_dir,
            data_dir / "chunks" / "chunks.jsonl",
        )
        vectors = embedder.embed_chunks([chunk.text for chunk in chunks])
        manifest = Manifest(
            embedding_model=settings.embedding_model,
            dimensions=vectors.shape[1],
            chunk_count=len(chunks),
            built_at=datetime.now(UTC),
            source_hashes={s.id: load_raw_page(s, raw_dir).metadata.sha256 for s in sources},
        )
        VectorStore(vectors, chunks, manifest).save(temporary)
        # Answers are checked against these, so they must always match the live index.
        (temporary / "records").mkdir()
        for source in sources:
            shutil.copy(processed_dir / f"{source.id}.json", temporary / "records")
        # Check the saved files, as the app will read them, before publishing.
        VectorStore.load(settings.embedding_model, temporary)
        publish(*folders)
        return VectorStore.load(settings.embedding_model, live)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the search index.")
    parser.add_argument(
        "--skip-fetch", action="store_true", help="reuse the saved pages in data/raw"
    )
    arguments = parser.parse_args()
    sources = load_sources()
    try:
        store = build(sources, load_settings(), fetch=not arguments.skip_fetch)
    except (IngestionError, IndexUnavailableError, OSError) as error:
        print(f"Build failed, live index not replaced: {error}", file=sys.stderr)
        return 1
    print(summarise(store.chunks, len(sources)))
    print(f"\nIndex built with {store.manifest.embedding_model}")
    print(f"{store.manifest.chunk_count} vectors of {store.manifest.dimensions} dimensions")
    print(f"Saved to {DATA_DIR / 'index'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
