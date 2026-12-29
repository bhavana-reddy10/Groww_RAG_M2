import httpx
import pytest

from src.config import load_sources
from src.ingestion import fetch
from src.ingestion.errors import IngestionError
from src.ingestion.storage import load_raw_page

SOURCES = load_sources()[:2]
PAGE = b'<script id="__NEXT_DATA__">{}</script>'


@pytest.fixture(autouse=True)
def sleeps(monkeypatch):
    """Record delays instead of waiting."""
    calls = []
    monkeypatch.setattr(fetch.time, "sleep", calls.append)
    return calls


def run(tmp_path, second_page, robots=None):
    """Fetch two pages, the second answered by second_page. Returns requested URLs."""
    requested = []

    def handler(request):
        url = str(request.url)
        requested.append(url)
        if url == fetch.ROBOTS_URL:
            return robots or httpx.Response(200, text="User-agent: *\nDisallow: /v1/api/*")
        return httpx.Response(200, content=PAGE) if url == SOURCES[0].url else second_page()

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        fetch.fetch_all(client, SOURCES, delay=1, raw_dir=tmp_path)
    return requested


def test_pages_are_saved_and_reloaded(tmp_path, sleeps):
    requested = run(tmp_path, lambda: httpx.Response(200, content=PAGE))

    assert requested == [fetch.ROBOTS_URL, *(s.url for s in SOURCES)]
    assert sleeps == [1, 1]
    page = load_raw_page(SOURCES[1], tmp_path)
    assert page.content == PAGE
    assert page.metadata.url == SOURCES[1].url
    assert page.metadata.status == 200


def test_temporary_errors_are_retried_with_increasing_delay(tmp_path, sleeps):
    responses = iter([httpx.Response(503), httpx.Response(429), httpx.Response(200, content=PAGE)])
    run(tmp_path, lambda: next(responses))

    assert sleeps == [1, 1, 2, 4]


def timeout():
    raise httpx.ReadTimeout("slow")


@pytest.mark.parametrize(
    ("second_page", "message"),
    [
        (timeout, "ReadTimeout after 3 attempts"),
        (lambda: httpx.Response(500), "HTTP 500 after 3 attempts"),
        (lambda: httpx.Response(404), "HTTP 404"),
        (lambda: httpx.Response(301, headers={"location": "/"}), "redirects to /"),
        (lambda: httpx.Response(200, text="Are you human?"), "no __NEXT_DATA__"),
    ],
)
def test_one_bad_page_means_nothing_is_saved(tmp_path, second_page, message):
    with pytest.raises(IngestionError, match=message) as error:
        run(tmp_path, second_page)

    assert SOURCES[1].url in str(error.value)
    assert list(tmp_path.iterdir()) == []


def test_real_client_does_not_follow_redirects():
    with fetch.make_client() as client:
        assert client.follow_redirects is False


@pytest.mark.parametrize(
    "robots",
    [httpx.Response(200, text="User-agent: *\nDisallow: /mutual-funds/"), httpx.Response(403)],
)
def test_robots_can_stop_the_fetch(tmp_path, robots):
    with pytest.raises(IngestionError, match="robots.txt"):
        run(tmp_path, lambda: httpx.Response(200, content=PAGE), robots)


def test_altered_saved_page_is_rejected(tmp_path):
    run(tmp_path, lambda: httpx.Response(200, content=PAGE))
    (tmp_path / f"{SOURCES[0].id}.html").write_bytes(b"changed")

    with pytest.raises(IngestionError, match="hash"):
        load_raw_page(SOURCES[0], tmp_path)


def test_missing_saved_page_is_reported(tmp_path):
    with pytest.raises(IngestionError, match="not found"):
        load_raw_page(SOURCES[0], tmp_path)
