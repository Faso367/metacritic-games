import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest

from metacritic_games.infrastructure.sources.enrichment_common import EnrichmentError
from metacritic_games.infrastructure.sources.enrichment_youtube import (
    YouTube,
    Video,
    _caption_text,
    _caption_url_allowed,
    _caption_urls,
)


def test_search_deduplicates_and_ranks_without_language_filter(monkeypatch):
    youtube = YouTube()
    high = "a1234567890"
    unknown = "b1234567890"
    lower = "c1234567890"
    queries = []

    async def query(terms):
        queries.append(terms)
        if terms.endswith("ゲーム実況"):
            return [{"id": high, "view_count": 110}]
        if terms != "Game II":
            return []
        return [
            {"id": lower, "view_count": 10},
            {"id": high, "view_count": 80},
            {"id": unknown},
            {"id": "d1234567890", "view_count": 900, "live_status": "is_live"},
            {"id": "e1234567890", "view_count": 800, "availability": "private"},
        ]

    details = AsyncMock(return_value=Video(unknown, "Game II", {"view_count": 100}))
    monkeypatch.setattr(youtube, "_search_query", query)
    monkeypatch.setattr(youtube, "details", details)
    assert [(hit.id, hit.views) for hit in asyncio.run(youtube.search("Game II"))] == [
        (high, 110), (unknown, 100), (lower, 10),
    ]
    details.assert_awaited_once_with(unknown)
    assert any("прохождение" in query for query in queries)
    assert any("comentarios" in query for query in queries)


def test_partial_search_failure_uses_successful_queries(monkeypatch):
    youtube = YouTube()

    async def query(terms):
        if terms.endswith("ゲーム実況"):
            raise EnrichmentError("search failed")
        return [{"id": "a1234567890", "view_count": 110}]

    monkeypatch.setattr(youtube, "_search_query", query)
    hits = asyncio.run(youtube.search("Game II"))
    assert [(hit.id, hit.views) for hit in hits] == [("a1234567890", 110)]


def test_search_raises_only_when_every_query_fails(monkeypatch):
    youtube = YouTube()

    async def query(terms):
        raise EnrichmentError(f"search failed: {terms}")

    monkeypatch.setattr(youtube, "_search_query", query)
    with pytest.raises(EnrichmentError, match="all queries failed"):
        asyncio.run(youtube.search("Game II"))


def test_captions_prefer_original_language_and_drop_translated_duplicates():
    base = "https://www.youtube.com/api/timedtext?lang=ja"
    original = {"url": base, "ext": "json3"}
    assert _caption_urls({
        "language": "ja-JP",
        "subtitles": {"en": [{"url": "https://www.youtube.com/api/timedtext?lang=en", "ext": "json3"}]},
        "automatic_captions": {
            "ja": [original], "ja-orig": [original],
            "en": [{"url": f"{base}&tlang=en", "ext": "json3"}],
        },
    }) == [base, "https://www.youtube.com/api/timedtext?lang=en"]
    assert _caption_text({"events": [
        {}, {"segs": [{"utf8": "[音楽]"}]}, {"segs": [{"utf8": "ボス"}, {"utf8": "が来た！"}]},
        {"segs": [{"utf8": "ボスが来た！"}]},
    ]}) == "ボスが来た！"


def test_caption_urls_reject_non_youtube_hosts_and_insecure_forms():
    allowed = [
        "https://www.youtube.com/api/timedtext?lang=ja",
        "https://youtube.com/api/timedtext?lang=ja",
        "https://sub.googlevideo.com/api/timedtext?lang=ja",
    ]
    rejected = [
        "http://www.youtube.com/api/timedtext?lang=ja",
        "https://youtube.com.evil.example/api/timedtext?lang=ja",
        "https://evil.example.com/api/timedtext?lang=ja",
        "https://user:pass@www.youtube.com/api/timedtext?lang=ja",
        "https://www.youtube.com:8080/api/timedtext?lang=ja",
    ]
    for url in allowed:
        assert _caption_url_allowed(url), url
    for url in rejected:
        assert not _caption_url_allowed(url), url
    assert set(_caption_urls({
        "automatic_captions": {
            "ja": [{"url": url, "ext": "json3"} for url in [*allowed, *rejected]],
        },
    })) == set(allowed)


def test_caption_redirect_is_an_error_and_size_limit_is_enforced(monkeypatch):
    client_type = httpx.AsyncClient

    def redirecting(request):
        return httpx.Response(302, headers={"location": "https://evil.example/captions"})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client_type(transport=httpx.MockTransport(redirecting), **kw))
    video = Video("a1234567890", "Example", {
        "subtitles": {"ja": [{"url": "https://www.youtube.com/api/timedtext?lang=ja", "ext": "json3"}]},
    })
    with pytest.raises(EnrichmentError, match="redirect"):
        asyncio.run(YouTube().captions(video))

    monkeypatch.setenv("ENRICHMENT_YOUTUBE_CAPTION_MAX_BYTES", "64")

    def oversized(request):
        return httpx.Response(200, content=b'{"events": ["' + b"x" * 200 + b'"]}')

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client_type(transport=httpx.MockTransport(oversized), **kw))
    with pytest.raises(EnrichmentError, match="exceeds 64 bytes"):
        asyncio.run(YouTube().captions(video))


@pytest.mark.parametrize("status", [404, 429])
def test_caption_absence_and_http_failure_have_different_results(monkeypatch, status):
    client_type = httpx.AsyncClient
    handler = lambda request: httpx.Response(status)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client_type(transport=httpx.MockTransport(handler), **kw))
    video = Video("a1234567890", "Example", {
        "subtitles": {"ja": [{"url": "https://www.youtube.com/api/timedtext?lang=ja", "ext": "json3"}]},
    })
    if status == 404:
        assert asyncio.run(YouTube().captions(video)) == ""
    else:
        with pytest.raises(EnrichmentError, match="HTTP 429"):
            asyncio.run(YouTube().captions(video))
