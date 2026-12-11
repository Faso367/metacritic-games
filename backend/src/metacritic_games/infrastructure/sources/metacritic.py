import asyncio
import logging
import os
import re
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup, Tag

from .metacritic_html import (
    METACRITIC_URL,
    MetacriticSourceError,
    game_slugs,
    parse_game,
    parse_reviews,
)

_LOG = logging.getLogger(__name__)
_BROWSE = "/browse/game/all/all/all-time/new/"
_TEMPORARY_HTTP = {408, 429, 500, 502, 503, 504}
_SLUG = re.compile(r"[a-z0-9][a-z0-9-]*")


class MetacriticSource:
    def __init__(self) -> None:
        base_url = os.getenv("FIRECRAWL_BASE_URL", "http://127.0.0.1:3002").rstrip("/")
        self._scrape_url = f"{base_url}/v2/scrape"
        api_key = os.getenv("FIRECRAWL_API_KEY", "").strip()
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._timeout = int(os.getenv("FIRECRAWL_TIMEOUT_SECONDS", "45"))
        concurrency = int(os.getenv("FIRECRAWL_CONCURRENCY", "4"))
        if self._timeout < 1 or concurrency < 1:
            raise ValueError("Firecrawl timeout and concurrency must be positive")
        self._slots = asyncio.Semaphore(concurrency)

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            headers=self._headers, timeout=self._timeout + 10, trust_env=False
        )

    async def _request(
        self, client: httpx.AsyncClient, target: str, format_name: str
    ) -> httpx.Response:
        body = {
            "url": target,
            "formats": [format_name],
            "onlyMainContent": False,
            "timeout": self._timeout * 1000,
        }
        try:
            async with self._slots:
                response = await client.post(self._scrape_url, json=body)
        except httpx.TransportError:
            response = None
        if response is not None and response.status_code not in _TEMPORARY_HTTP:
            return response
        await asyncio.sleep(1)
        async with self._slots:
            return await client.post(self._scrape_url, json=body)

    async def _scrape(
        self, client: httpx.AsyncClient, path: str, *, format_name: str = "html"
    ) -> tuple[Tag, dict]:
        target = urljoin(METACRITIC_URL, path)
        try:
            response = await self._request(client, target, format_name)
            response.raise_for_status()
            payload = response.json()
        except httpx.HTTPStatusError as exc:
            raise MetacriticSourceError(
                f"Firecrawl HTTP {exc.response.status_code} for {path}"
            ) from exc
        except (httpx.RequestError, ValueError) as exc:
            raise MetacriticSourceError(f"Firecrawl request failed for {path}") from exc

        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict) or payload.get("success") is not True:
            raise MetacriticSourceError(f"Firecrawl scrape failed for {path}")
        metadata = data.get("metadata")
        if not isinstance(metadata, dict) or metadata.get("statusCode") != 200:
            status = metadata.get("statusCode") if isinstance(metadata, dict) else None
            raise MetacriticSourceError(f"Metacritic HTTP {status} for {path}")

        final_url = metadata.get("url") or target
        if not isinstance(final_url, str):
            raise MetacriticSourceError(f"Firecrawl returned an invalid URL for {path}")
        try:
            final = urlsplit(final_url)
        except ValueError as exc:
            raise MetacriticSourceError(
                f"Firecrawl returned an invalid URL for {path}"
            ) from exc
        requested = urlsplit(target)
        if (
            final.hostname not in {"www.metacritic.com", "metacritic.com"}
            or final.path.rstrip("/") != requested.path.rstrip("/")
            or parse_qs(final.query) != parse_qs(requested.query)
        ):
            raise MetacriticSourceError(f"Metacritic redirected {path}")
        markup = data.get(format_name)
        if not isinstance(markup, str) or not markup.strip():
            raise MetacriticSourceError(
                f"Firecrawl returned no {format_name} for {path}"
            )
        return BeautifulSoup(markup, "html.parser"), metadata

    async def discover(self, page: int) -> list[str]:
        if type(page) is not int or page < 0:
            raise ValueError("Discovery page must be a non-negative integer")
        path = "/game/" if page == 0 else f"{_BROWSE}?page={page}"
        async with self._client() as client:
            document, _ = await self._scrape(client, path)

        if page == 0:
            section = document.select_one('[data-testid="new-game-release-carousel"]')
            slugs = game_slugs(section)[:20] if section else []
        else:
            rows = document.select('main [data-testid="filter-results"]')
            slugs = list(
                dict.fromkeys(slug for row in rows for slug in game_slugs(row))
            )
            main = document.select_one("main")
            if not rows and main and main.find("p", string="No results found"):
                return []
        if not slugs:
            raise MetacriticSourceError(f"Unable to read game listing at {path}")
        return slugs

    async def fetch_game(self, slug: str) -> dict:
        if not _SLUG.fullmatch(slug):
            raise ValueError("Invalid Metacritic game slug")
        path = f"/game/{slug}/"
        async with self._client() as client:
            document, metadata = await self._scrape(client, path, format_name="rawHtml")
            game, platforms = parse_game(document, metadata, slug)
            jobs = [
                (platform, kind)
                for platform in platforms
                for kind in ("critic", "user")
            ]
            results = await asyncio.gather(
                *(
                    self._platform_reviews(client, slug, platform, kind)
                    for platform, kind in jobs
                )
            )

        game["platforms"] = platforms
        for kind in ("critic", "user"):
            game[f"{kind}_reviews"] = list(
                dict.fromkeys(
                    text
                    for (_, job_kind), reviews in zip(jobs, results, strict=True)
                    if job_kind == kind
                    for text in reviews
                )
            )
        return game

    async def _platform_reviews(
        self, client: httpx.AsyncClient, slug: str, platform: dict, kind: str
    ) -> list[str]:
        key = "metascore" if kind == "critic" else "user_score"
        path = f"/game/{slug}/{kind}-reviews/?platform={platform['slug']}"
        try:
            document, _ = await self._scrape(client, path)
            score, reviews = parse_reviews(document, slug, platform["name"], kind)
        except MetacriticSourceError as exc:
            platform[f"{key}_error"] = True
            _LOG.warning("Unable to refresh %s: %s", path, exc)
            return []
        platform[key] = score
        return reviews
