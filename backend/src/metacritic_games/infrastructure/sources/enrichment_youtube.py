import asyncio
import logging
import html
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx

from .enrichment_common import EnrichmentError, positive_int, run_process


logger = logging.getLogger(__name__)
_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_NON_LETSPLAY = re.compile(
    r"\bno commentary\b|\bбез комментариев\b|\bsin comentarios\b|\bsem coment[aá]rios\b|"
    r"\bohne kommentar\b|\bsans commentaire\b|無実況|実況なし|"
    r"\b(?:launch|release date|announcement|official|gameplay|story|reveal|teaser)\s+trailer\b|"
    r"\btrailer(?=\s*(?:$|[-|:–—\[(]))|\b(?:трейлер|tráiler)\b",
    re.IGNORECASE,
)
_REVIEW_WORD = r"(?:reviews?|обзор|рецензия|reseña|an[aá]lisis|cr[ií]tica|an[aá]lise|recensione|testbericht)"
_REVIEW = re.compile(
    rf"^\s*{_REVIEW_WORD}\b|\b{_REVIEW_WORD}\b(?=\s*(?:[.!?]*$|[-|:–—\[(]|(?:and|&|\+)\s+gameplay\b))|"
    r"レビュー|리뷰|游戏评测|遊戲評測",
    re.IGNORECASE,
)
_UNAVAILABLE = {"private", "premium_only", "subscriber_only", "needs_auth"}
_QUERIES = (
    "", "let's play gameplay walkthrough", "летсплей прохождение", "gameplay con comentarios",
    "gameplay comentado", "let's play deutsch", "let's play français", "ゲーム実況", "实况解说", "실황 플레이",
)
_CAPTION_HOSTS = ("youtube.com", "googlevideo.com")
_CAPTION_MAX_BYTES_DEFAULT = 10 * 1024 * 1024


@dataclass(frozen=True)
class Video:
    id: str
    title: str
    metadata: dict

    @property
    def url(self) -> str:
        return f"https://www.youtube.com/watch?v={self.id}"

    @property
    def accessible(self) -> bool:
        return (
            self.metadata.get("live_status") not in {"is_live", "is_upcoming", "post_live"}
            and self.metadata.get("availability") not in _UNAVAILABLE
        )

    def explicitly_not_letsplay(self, game_title: str) -> bool:
        # A game's name can itself contain a word that denotes a video format.
        title = re.sub(re.escape(game_title), " ", self.title, count=1, flags=re.IGNORECASE)
        return bool(_NON_LETSPLAY.search(title) or _REVIEW.search(title))


@dataclass(frozen=True)
class SearchHit:
    id: str
    views: int | None
    details: Video | None = None


def _views(metadata: dict) -> int | None:
    views = metadata.get("view_count")
    return views if type(views) is int and views >= 0 else None


def _caption_url_allowed(url: str) -> bool:
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    return (
        parts.scheme == "https"
        and port in (None, 443)
        and parts.username is None
        and parts.password is None
        and any(host == base or host.endswith("." + base) for base in _CAPTION_HOSTS)
    )


def _caption_urls(metadata: dict) -> list[str]:
    audio_language = (metadata.get("language") or "").split("-")[0].lower()
    tracks = []
    for automatic, key in enumerate(("subtitles", "automatic_captions")):
        for language, formats in (metadata.get(key) or {}).items():
            for entry in formats:
                url = entry.get("url")
                if entry.get("ext") != "json3" or not isinstance(url, str) or not _caption_url_allowed(url):
                    continue
                if "tlang" in parse_qs(urlsplit(url).query):
                    continue
                same_language = language.split("-")[0].lower() == audio_language
                # The -orig alias ordinarily duplicates an unmarked track at the same URL.
                rank = (not same_language, automatic, not language.endswith("-orig"))
                tracks.append((rank, url))
    return list(dict.fromkeys(url for _, url in sorted(tracks)))


def _caption_text(payload: dict) -> str:
    if not isinstance(payload.get("events"), list):
        raise ValueError("missing events in JSON3 captions")
    lines = []
    for event in payload["events"]:
        text = html.unescape("".join(segment.get("utf8", "") for segment in event.get("segs", ())))
        text = " ".join(text.split())
        spoken = re.sub(r"\[[^\]]*\]|\([^)]*\)|【[^】]*】", "", text)
        if not any(char.isalpha() for char in spoken) or (lines and text == lines[-1]):
            continue
        lines.append(text)
    return "\n".join(lines)


class YouTube:
    def __init__(self) -> None:
        self._results = positive_int("ENRICHMENT_YOUTUBE_RESULTS", 5)
        self._timeout = positive_int("ENRICHMENT_YOUTUBE_TIMEOUT", 60)
        self._audio_timeout = positive_int("ENRICHMENT_AUDIO_TIMEOUT", 900)
        self._caption_max_bytes = positive_int("ENRICHMENT_YOUTUBE_CAPTION_MAX_BYTES", _CAPTION_MAX_BYTES_DEFAULT)
        self._proxy = os.getenv("ENRICHMENT_YOUTUBE_PROXY")
        self._slots = asyncio.Semaphore(3)

    async def _run(self, *args: str, operation: str, timeout: int | None = None) -> str:
        proxy_args = ["--proxy", self._proxy] if self._proxy is not None else []
        command = [
            sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-cache-dir", "--no-playlist", "--no-warnings",
            "--socket-timeout", str(min(self._timeout, 15)), "--retries", "1", "--extractor-retries", "1",
            *proxy_args, *args,
        ]
        async with self._slots:
            return await run_process(command, timeout or self._timeout, operation)

    async def _metadata(self, url: str, *, flat: bool) -> dict:
        args = ["--flat-playlist"] if flat else ["--ignore-no-formats-error"]
        operation = "YouTube search" if flat else "YouTube video metadata"
        raw = await self._run(*args, "--skip-download", "--dump-single-json", "--", url, operation=operation)
        try:
            metadata = json.loads(raw)
        except ValueError as error:
            raise EnrichmentError(f"{operation}: invalid JSON") from error
        if not isinstance(metadata, dict):
            raise EnrichmentError(f"{operation}: expected a JSON object")
        return metadata

    async def _search_query(self, query: str) -> list[dict]:
        result = await self._metadata(f"ytsearch{self._results}:{query}", flat=True)
        entries = result.get("entries")
        if not isinstance(entries, list) or any(not isinstance(entry, dict) for entry in entries):
            raise EnrichmentError("YouTube search: malformed entries")
        return entries

    async def search(self, title: str) -> list[SearchHit]:
        queries = (f"{title} {terms}".strip() for terms in _QUERIES)
        results = await asyncio.gather(*(self._search_query(query) for query in queries), return_exceptions=True)
        failures = [result for result in results if isinstance(result, BaseException)]
        entries_groups = [result for result in results if not isinstance(result, BaseException)]
        for failure in failures:
            logger.warning("YouTube search query failed: %s", failure)
        if not entries_groups:
            raise EnrichmentError("YouTube search: all queries failed") from failures[0]
        hits: dict[str, SearchHit] = {}
        for entries in entries_groups:
            for entry in entries:
                video_id = entry.get("id")
                if not isinstance(video_id, str) or not _VIDEO_ID.fullmatch(video_id):
                    continue
                video = Video(video_id, str(entry.get("title") or ""), entry)
                if not video.accessible or video.explicitly_not_letsplay(title):
                    continue
                views = _views(entry)
                previous = hits.get(video_id)
                if previous is None or (views is not None and (previous.views is None or views > previous.views)):
                    hits[video_id] = SearchHit(video_id, views)

        for hit in list(hits.values()):
            if hit.views is None:
                video = await self.details(hit.id)
                hits[hit.id] = SearchHit(hit.id, _views(video.metadata), video)
        # Known view counts rank first; a candidate without views is skipped by the caller.
        return sorted(hits.values(), key=lambda hit: (hit.views is None, -(hit.views or 0), hit.id))

    async def details(self, video_id: str) -> Video:
        metadata = await self._metadata(f"https://www.youtube.com/watch?v={video_id}", flat=False)
        title = metadata.get("title")
        if metadata.get("id") != video_id or not isinstance(title, str) or not title.strip():
            raise EnrichmentError("YouTube video metadata: unexpected video ID or missing title")
        return Video(video_id, title, metadata)

    async def captions(self, video: Video) -> str:
        urls = _caption_urls(video.metadata)
        if not urls:
            return ""
        failure = None
        async with httpx.AsyncClient(
            timeout=min(self._timeout, 30), proxy=self._proxy or None, trust_env=self._proxy is None,
            follow_redirects=False, headers=video.metadata.get("http_headers") or None,
        ) as client:
            for url in urls:
                try:
                    text = await self._read_caption_track(client, url)
                except (EnrichmentError, httpx.HTTPError, ValueError, TypeError, AttributeError) as error:
                    failure = error
                    continue
                if text:
                    return text
        if failure is not None:
            if isinstance(failure, EnrichmentError):
                raise failure
            if isinstance(failure, httpx.HTTPStatusError):
                reason = f"HTTP {failure.response.status_code}"
            else:
                reason = type(failure).__name__
            raise EnrichmentError(f"YouTube captions for {video.id}: {reason}") from failure
        return ""

    async def _read_caption_track(self, client: httpx.AsyncClient, url: str) -> str:
        async with client.stream("GET", url) as response:
            if response.status_code in {404, 410}:
                return ""
            if response.is_redirect:
                raise EnrichmentError("caption URL redirected")
            response.raise_for_status()
            content = bytearray()
            async for chunk in response.aiter_bytes():
                content.extend(chunk)
                if len(content) > self._caption_max_bytes:
                    raise EnrichmentError(
                        f"caption track exceeds {self._caption_max_bytes} bytes"
                    )
        if not content.strip():
            return ""
        return _caption_text(json.loads(bytes(content)))

    async def download_audio(self, video: Video, directory: Path) -> Path:
        await self._run(
            "--format", "bestaudio", "--output", str(directory / "audio.%(ext)s"), "--", video.url,
            operation="YouTube audio download", timeout=self._audio_timeout,
        )
        files = [path for path in directory.glob("audio.*") if path.is_file()]
        if len(files) != 1 or not files[0].stat().st_size:
            raise EnrichmentError(f"YouTube audio download: expected one audio file for {video.id}")
        return files[0]
