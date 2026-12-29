import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest

from src.config import load_settings, load_sources
from src.ingestion import build as build_module
from src.ingestion.build import build, build_lock
from src.ingestion.embed import QUERY_INSTRUCTION, Embedder
from src.ingestion.errors import IngestionError
from src.ingestion.storage import make_raw_page, save_raw_page
from src.vector_store import IndexUnavailableError, VectorStore

SETTINGS = load_settings()
MODEL = SETTINGS.embedding_model
SOURCE = next(s for s in load_sources() if s.id == "hdfc-large-cap")
PAGE = (Path(__file__).parent / "fixtures" / "hdfc-large-cap.html").read_bytes()


class FakeEmbedder:
    """Gives each chunk its own direction, so search results are predictable."""

    max_tokens = 512

    def __init__(self, model_name, revision):
        pass

    def count_tokens(self, text):
        return 10

    def embed_chunks(self, texts):
        return np.eye(len(texts), 8, dtype=np.float32)


class BrokenEmbedder(FakeEmbedder):
    def embed_chunks(self, texts):
        raise OSError("model failed")


class UnnormalisedEmbedder(FakeEmbedder):
    def embed_chunks(self, texts):
        return super().embed_chunks(texts) * 2


class NanEmbedder(FakeEmbedder):
    def embed_chunks(self, texts):
        return super().embed_chunks(texts) * np.nan


class MissingRowEmbedder(FakeEmbedder):
    def embed_chunks(self, texts):
        return super().embed_chunks(texts)[1:]


@pytest.fixture
def data_dir(tmp_path):
    page = make_raw_page(SOURCE, PAGE, 200, datetime(2026, 12, 27, 8, tzinfo=UTC))
    save_raw_page(page, tmp_path / "raw")
    return tmp_path


def run(data_dir, embedder=FakeEmbedder):
    return build([SOURCE], SETTINGS, fetch=False, data_dir=data_dir, make_embedder=embedder)


def index_files(data_dir):
    files = (path for path in (data_dir / "index").rglob("*") if path.is_file())
    return {path.name: path.read_bytes() for path in files}


def test_build_creates_a_complete_index(data_dir):
    run(data_dir)
    store = VectorStore.load(MODEL, data_dir / "index")

    assert store.vectors.shape == (7, 8)
    assert len(store.chunks) == 7
    assert store.manifest.embedding_model == MODEL
    metadata = json.loads((data_dir / "raw" / f"{SOURCE.id}.meta.json").read_text())
    assert store.manifest.source_hashes == {SOURCE.id: metadata["sha256"]}
    record = f"{SOURCE.id}.json"
    saved = (data_dir / "index" / "records" / record).read_text(encoding="utf-8")
    assert saved == (data_dir / "processed" / record).read_text(encoding="utf-8")
    assert not (data_dir / "index.tmp").exists()


def test_rebuild_replaces_the_index(data_dir):
    first = run(data_dir).manifest.built_at

    assert run(data_dir).manifest.built_at > first
    assert not (data_dir / "index.old").exists()


@pytest.mark.parametrize(
    "embedder", [BrokenEmbedder, UnnormalisedEmbedder, NanEmbedder, MissingRowEmbedder]
)
def test_bad_embeddings_keep_the_old_index(data_dir, embedder):
    run(data_dir)
    before = index_files(data_dir)

    with pytest.raises((OSError, IndexUnavailableError)):
        run(data_dir, embedder)

    assert index_files(data_dir) == before


def test_bad_page_keeps_the_old_index(data_dir):
    run(data_dir)
    before = index_files(data_dir)
    (data_dir / "raw" / f"{SOURCE.id}.html").write_bytes(b"changed")

    with pytest.raises(IngestionError, match=SOURCE.id):
        run(data_dir)

    assert index_files(data_dir) == before


def test_failed_swap_restores_the_old_index(data_dir, monkeypatch):
    run(data_dir)
    before = index_files(data_dir)
    replace = Path.replace

    def fail_on_new_index(path, target):
        if path.name == "index.tmp":
            raise PermissionError("in use")
        return replace(path, target)

    monkeypatch.setattr(Path, "replace", fail_on_new_index)
    with pytest.raises(PermissionError):
        run(data_dir)

    assert index_files(data_dir) == before


def test_crash_during_swap_is_repaired_by_the_next_build(data_dir):
    run(data_dir)
    before = index_files(data_dir)
    (data_dir / "index").replace(data_dir / "index.old")

    with pytest.raises(OSError):
        run(data_dir, BrokenEmbedder)

    assert index_files(data_dir) == before


def test_only_one_build_runs_at_a_time(data_dir):
    with build_lock(data_dir / "build.lock"):
        with pytest.raises(IngestionError, match="already running"):
            run(data_dir)

    run(data_dir)  # works once the lock is released


@pytest.mark.parametrize("skip", [True, False])
def test_skip_fetch_option(monkeypatch, skip):
    calls = []

    def fake_build(sources, settings, fetch):
        calls.append(fetch)
        raise IngestionError("stop here")

    monkeypatch.setattr(build_module, "build", fake_build)
    monkeypatch.setattr("sys.argv", ["build"] + ["--skip-fetch"] * skip)

    assert build_module.main() == 1
    assert calls == [not skip]


def test_model_mismatch_is_refused(data_dir):
    run(data_dir)

    with pytest.raises(IndexUnavailableError, match="built with BAAI/bge-small"):
        VectorStore.load("BAAI/bge-large-en-v1.5", data_dir / "index")


@pytest.mark.parametrize("name", ["manifest.json", "chunks.jsonl", "vectors.npy"])
def test_missing_or_damaged_index_is_refused(data_dir, name):
    run(data_dir)
    path = data_dir / "index" / name

    path.write_bytes(b"")
    with pytest.raises(IndexUnavailableError, match="src.ingestion.build"):
        VectorStore.load(MODEL, data_dir / "index")

    path.unlink()
    with pytest.raises(IndexUnavailableError, match=f"{name} not found"):
        VectorStore.load(MODEL, data_dir / "index")


def test_search_ranks_only_the_requested_scheme(data_dir):
    store = run(data_dir)
    store.chunks[0].scheme_id = "another-scheme"
    query = np.array([0.9, 0.1, 0.4, 0, 0, 0, 0, 0], dtype=np.float32)

    results = store.search(query, SOURCE.id)

    assert len(results) == 6
    assert results[0][0].chunk_id == store.chunks[2].chunk_id
    assert results[0][1] == pytest.approx(0.4)
    assert store.search(query, "unknown") == []


def test_instruction_is_added_to_queries_only(monkeypatch):
    embedded = []
    embedder = Embedder.__new__(Embedder)  # without loading the model
    monkeypatch.setattr(
        embedder, "embed_chunks", lambda texts: embedded.append(texts) or np.eye(1), raising=False
    )
    embedder.embed_query("question")

    assert embedded == [[QUERY_INSTRUCTION + "question"]]


def test_real_model_counts_and_embeds_text():
    embedder = Embedder(MODEL, SETTINGS.embedding_revision)
    short, long = "exit load", "exit load " * 400

    assert embedder.count_tokens(short) == 4  # two words and two markers
    assert embedder.count_tokens(long) == 802  # not cut, so the build can reject it
    alone, together = embedder.embed_chunks([short]), embedder.embed_chunks([short, long])
    assert together.shape == (2, 384)
    assert np.allclose(np.linalg.norm(together, axis=1), 1)
    assert np.allclose(alone[0], together[0], atol=1e-5)  # padding has no effect
