"""Fetch the listed scheme pages: python -m src.ingestion.fetch"""

import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.robotparser import RobotFileParser

import httpx

from src.config import RAW_DIR, Source, load_settings, load_sources
from src.ingestion.errors import IngestionError
from src.ingestion.storage import RawPage, make_raw_page, save_raw_page

ROBOTS_URL = "https://groww.in/robots.txt"
USER_AGENT = "Mozilla/5.0 (compatible; mutual-fund-faq/0.1)"
TIMEOUT_SECONDS = 30
MAX_ATTEMPTS = 3


def make_client() -> httpx.Client:
    # Redirects are not followed: they could lead to a different scheme.
    return httpx.Client(
        headers={"User-Agent": USER_AGENT},
        timeout=TIMEOUT_SECONDS,
        follow_redirects=False,
    )


def get_with_retries(client: httpx.Client, url: str, delay: float) -> httpx.Response:
    """GET a URL, retrying timeouts, 429 and 5xx with increasing delays."""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = client.get(url)
            if response.status_code != 429 and response.status_code < 500:
                return response
            problem = f"HTTP {response.status_code}"
        except httpx.TransportError as error:
            problem = type(error).__name__
        if attempt < MAX_ATTEMPTS:
            time.sleep(delay * 2**attempt)
    raise IngestionError(f"{url}: {problem} after {MAX_ATTEMPTS} attempts")


def check_robots(client: httpx.Client, sources: list[Source], delay: float) -> None:
    """Stop if robots.txt disallows any listed page."""
    response = get_with_retries(client, ROBOTS_URL, delay)
    if response.status_code == 404:  # no robots.txt means no restrictions
        return
    if response.status_code != 200:
        raise IngestionError(f"{ROBOTS_URL}: HTTP {response.status_code}")
    robots = RobotFileParser()
    robots.parse(response.text.splitlines())
    for source in sources:
        if not robots.can_fetch(USER_AGENT, source.url):
            raise IngestionError(f"{source.id}: robots.txt disallows {source.url}")


def fetch_page(client: httpx.Client, source: Source, delay: float) -> RawPage:
    response = get_with_retries(client, source.url, delay)
    if response.status_code != 200:
        target = response.headers.get("location")
        detail = f", redirects to {target}" if target else ""
        raise IngestionError(
            f"{source.id}: {source.url} returned HTTP {response.status_code}{detail}"
        )
    if b"__NEXT_DATA__" not in response.content:
        raise IngestionError(f"{source.id}: {source.url} has no __NEXT_DATA__ (error page?)")
    return make_raw_page(source, response.content, response.status_code, datetime.now(UTC))


def fetch_all(
    client: httpx.Client, sources: list[Source], delay: float, raw_dir: Path = RAW_DIR
) -> None:
    """Fetch every page, then save them. If any page fails, nothing is saved."""
    check_robots(client, sources, delay)
    pages = []
    for source in sources:
        time.sleep(delay)
        pages.append(fetch_page(client, source, delay))
        print(f"Fetched {source.id}")
    for page in pages:
        save_raw_page(page, raw_dir)


def main() -> int:
    try:
        sources = load_sources()
        with make_client() as client:
            fetch_all(client, sources, load_settings().request_delay_seconds)
    except IngestionError as error:
        print(f"Fetch failed, nothing saved: {error}", file=sys.stderr)
        return 1
    print(f"Saved {len(sources)} pages to {RAW_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
