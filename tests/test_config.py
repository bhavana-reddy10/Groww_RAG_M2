import pytest
import yaml
from pydantic import ValidationError

from src.config import SETTINGS_PATH, load_settings


def write_settings(tmp_path, **changes):
    """Copy the real settings with changes applied; None removes a key."""
    data = yaml.safe_load(SETTINGS_PATH.read_text(encoding="utf-8")) | changes
    path = tmp_path / "settings.yaml"
    path.write_text(
        yaml.safe_dump({k: v for k, v in data.items() if v is not None}),
        encoding="utf-8",
    )
    return path


def test_project_settings_load():
    settings = load_settings()

    assert settings.embedding_model == "BAAI/bge-small-en-v1.5"
    assert settings.top_k == 3


def test_settings_are_read_from_the_file(tmp_path):
    assert load_settings(write_settings(tmp_path, top_k=5)).top_k == 5


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("embedding_model", ""),
        ("embedding_revision", "main"),
        ("top_k", 0),
        ("top_k", "three"),
        ("score_threshold", 1.5),
        ("keyword_boost", -0.1),
        ("llm_model", ""),
        ("llm_timeout_seconds", 0),
        ("llm_max_output_tokens", 0),
        ("request_delay_seconds", 0),
        ("max_question_chars", 0),
        ("staleness_limit_days", 0),
        ("top_k", None),  # missing key
        ("top_kk", 3),  # misspelled key
    ],
)
def test_invalid_settings_are_rejected(tmp_path, key, value):
    with pytest.raises(ValidationError, match=key):
        load_settings(write_settings(tmp_path, **{key: value}))


def test_empty_settings_file_is_rejected(tmp_path):
    path = tmp_path / "settings.yaml"
    path.write_text("", encoding="utf-8")

    with pytest.raises(ValidationError):
        load_settings(path)
