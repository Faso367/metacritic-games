import asyncio
import json
from urllib.parse import urlsplit

import httpx
import pytest
from bs4 import BeautifulSoup
from metacritic_games.infrastructure.sources.metacritic import (
    MetacriticSource,
    MetacriticSourceError,
)
from metacritic_games.infrastructure.sources.metacritic_html import parse_game

GAME_PATH = "/game/example/"
GAME_HTML = """
<script type="application/ld+json">
{"@type":"VideoGame","description":"The full description.","genre":"Action RPG",
"image":"https://cdn.example/cover.jpg",
"trailer":{"embedUrl":"https://cdn.jwplayer.com/players/example.html"}}
</script>
<main>
  <div data-testid="product-hero">
    <h1>Example</h1>
    <div data-testid="hero-summary-developer"><p><span>Developer:</span>Studio</p></div>
    <span class="iconify i-mc-platform:pclogo" title="PC"></span>
    <div data-testid="product-score">
      <div data-testid="global-score-header">User score</div>
      <span data-testid="global-score-value">8.7</span>
    </div>
  </div>
  <a data-testid="product-score-card" href="/game/example/critic-reviews/?platform=pc">
    <span class="iconify i-mc-platform:pclogo" title="PC"></span>
    <span class="c-siteReviewScore">94</span>
  </a>
  <div data-testid="product-score-card" to="/game/example/critic-reviews/?platform=nintendo-switch-2">
    <div class="game-platform-logo__text">Nintendo Switch 2</div>
    <span class="c-siteReviewScore">tbd</span>
  </div>
  <div data-testid="carousel-products"><h2>Related Games</h2>
    <a href="/game/related/">Related</a><a href="/game/related/?platform=pc">Duplicate</a>
    <a href="/game/example/">Self</a><a href="https://other.example/game/wrong/">Other</a>
  </div>
</main>
"""


def _reviews(kind, platform, value, quote="", slug="example"):
    overview = (
        '<div data-testid="score-card-overview" class="mb-12 border-none"></div>'
        if value is None
        else f'<div data-testid="score-card-overview"><div class="c-siteReviewScore">{value}</div></div>'
    )
    return f"""
    <main>
      <header><a href="/game/{slug}/">Example</a><div>
        <h1>Example {kind.title()} Reviews</h1>
        <p data-testid="subpage-header-platform">{platform}</p>
      </div></header>
      {overview}
      <div data-testid="product-reviews">
        <div data-testid="review-quote-text">{quote}</div>
        <div data-testid="review-quote-text">[SPOILER ALERT: This review contains spoilers.]</div>
      </div>
    </main>
    """


@pytest.fixture
def source(monkeypatch):
    monkeypatch.setenv("FIRECRAWL_BASE_URL", "http://firecrawl:3002")
    monkeypatch.setenv("FIRECRAWL_API_KEY", "local-test-key")
    monkeypatch.setenv("FIRECRAWL_CONCURRENCY", "2")
    monkeypatch.setenv("FIRECRAWL_TIMEOUT_SECONDS", "19")

    def create(pages):
        requests = []

        def handle(request):
            assert str(request.url) == "http://firecrawl:3002/v2/scrape"
            assert request.headers["Authorization"] == "Bearer local-test-key"
            body = json.loads(request.content)
            assert body["timeout"] == 19000
            assert body["onlyMainContent"] is False
            assert "maxAge" not in body
            target = urlsplit(body["url"])
            path = f"{target.path}?{target.query}" if target.query else target.path
            assert body["formats"] == ["rawHtml" if path == GAME_PATH else "html"]
            requests.append(path)
            page = pages[path]
            if isinstance(page, list):
                page = page.pop(0)
            if isinstance(page, Exception):
                raise page
            if isinstance(page, httpx.Response):
                return page
            overrides, markup = page if isinstance(page, tuple) else ({}, page)
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "data": {
                        body["formats"][0]: markup,
                        "metadata": {
                            "statusCode": 200,
                            "url": body["url"],
                            **overrides,
                        },
                    },
                },
            )

        adapter = MetacriticSource()
        monkeypatch.setattr(
            adapter,
            "_client",
            lambda: httpx.AsyncClient(
                transport=httpx.MockTransport(handle), headers=adapter._headers
            ),
        )
        return adapter, requests

    return create


def test_discovery_preserves_order_and_page_boundaries(source):
    browse = "/browse/game/all/all/all-time/new/"
    entries = [f'<a href="/game/new-{index}/">Game</a>' for index in range(24)]
    new = (
        '<main><a href="/game/outside/">Outside</a>'
        '<div data-testid="new-game-release-carousel">'
        '<a href="/game/new-0/?platform=pc">Duplicate</a>'
        + "".join(entries)
        + '</div><a href="/game/upcoming/">Upcoming</a></main>'
    )
    rows = lambda *slugs: (
        "<main>"
        + "".join(
            f'<div data-testid="filter-results"><a href="/game/{slug}/">Game</a></div>'
            for slug in slugs
        )
        + "</main>"
    )
    adapter, requests = source(
        {
            "/game/": new,
            browse + "?page=1": rows("new-0", "browse-a", "browse-a", "browse-b"),
            browse + "?page=2": rows("browse-c"),
            browse + "?page=3": "<main><p>No results found</p></main>",
        }
    )

    async def verify():
        assert await adapter.discover(0) == [f"new-{index}" for index in range(20)]
        assert await adapter.discover(1) == ["new-0", "browse-a", "browse-b"]
        assert await adapter.discover(2) == ["browse-c"]
        assert await adapter.discover(3) == []

    asyncio.run(verify())
    assert requests == ["/game/", *(f"{browse}?page={n}" for n in range(1, 4))]


def test_fetch_maps_scores_and_distinguishes_absence_from_failure(source):
    adapter, requests = source(
        {
            GAME_PATH: GAME_HTML,
            GAME_PATH + "critic-reviews/?platform=pc": _reviews(
                "critic", "PC", 93, "Critic prose"
            ),
            GAME_PATH + "user-reviews/?platform=pc": httpx.ReadTimeout("timeout"),
            GAME_PATH + "critic-reviews/?platform=nintendo-switch-2": _reviews(
                "critic", "Nintendo Switch 2", None, "Critic prose"
            ),
            GAME_PATH + "user-reviews/?platform=nintendo-switch-2": _reviews(
                "user", "Nintendo Switch 2", 0.0, "Player prose"
            ),
        }
    )
    result = asyncio.run(adapter.fetch_game("example"))
    assert result == {
        "slug": "example",
        "title": "Example",
        "developer": "Studio",
        "description": "The full description.",
        "cover_url": "https://cdn.example/cover.jpg",
        "video_url": "https://cdn.jwplayer.com/players/example.html",
        "source_url": "https://www.metacritic.com/game/example/",
        "genres": ["Action RPG"],
        "related_slugs": ["related"],
        "critic_reviews": ["Critic prose"],
        "user_reviews": ["Player prose"],
        "platforms": [
            {
                "slug": "pc",
                "name": "PC",
                "metascore": 93,
                "user_score": 8.7,
                "metascore_error": False,
                "user_score_error": True,
            },
            {
                "slug": "nintendo-switch-2",
                "name": "Nintendo Switch 2",
                "metascore": None,
                "user_score": 0.0,
                "metascore_error": False,
                "user_score_error": False,
            },
        ],
    }
    assert len(requests) == 6
    assert requests.count(GAME_PATH + "user-reviews/?platform=pc") == 2


def test_mismatched_review_pages_keep_card_scores(source):
    adapter, _ = source(
        {
            GAME_PATH: GAME_HTML,
            GAME_PATH + "critic-reviews/?platform=pc": _reviews(
                "critic", "Nintendo Switch 2", 98, "Wrong platform"
            ),
            GAME_PATH + "user-reviews/?platform=pc": _reviews(
                "user", "PC", 9.9, "Wrong game", slug="other"
            ),
            GAME_PATH + "critic-reviews/?platform=nintendo-switch-2": (
                {
                    "url": "https://www.metacritic.com/game/example/critic-reviews/?platform=pc"
                },
                _reviews("critic", "Nintendo Switch 2", 98, "Redirect"),
            ),
            GAME_PATH + "user-reviews/?platform=nintendo-switch-2": _reviews(
                "user", "Nintendo Switch 2", "tbd"
            ),
        }
    )
    result = asyncio.run(adapter.fetch_game("example"))
    pc, switch = result["platforms"]
    assert (pc["metascore"], pc["user_score"]) == (94, 8.7)
    assert pc["metascore_error"] and pc["user_score_error"]
    assert switch["metascore_error"]
    assert switch["user_score"] is None
    assert not switch["user_score_error"]
    assert result["critic_reviews"] == result["user_reviews"] == []


@pytest.mark.parametrize("status", [403, 404, 429, 503])
def test_firecrawl_success_cannot_mask_source_status(source, status):
    adapter, _ = source({GAME_PATH: ({"statusCode": status}, GAME_HTML)})
    with pytest.raises(MetacriticSourceError, match=f"Metacritic HTTP {status}"):
        asyncio.run(adapter.fetch_game("example"))


def test_unrecognized_listing_is_an_error(source):
    adapter, _ = source({"/game/": '<main><a href="/game/unscoped/">Game</a></main>'})
    with pytest.raises(MetacriticSourceError, match="Unable to read game listing"):
        asyncio.run(adapter.discover(0))


def test_temporary_firecrawl_error_is_retried(source):
    adapter, requests = source(
        {
            "/game/": [
                httpx.Response(408),
                (
                    '<main><div data-testid="new-game-release-carousel">'
                    '<a href="/game/example/">Example</a></div></main>'
                ),
            ]
        }
    )
    assert asyncio.run(adapter.discover(0)) == ["example"]
    assert requests == ["/game/", "/game/"]


def test_unrated_overview_can_contain_review_button(source):
    unrated = _reviews("user", "Nintendo Switch 2", None).replace(
        'class="mb-12 border-none"></div>',
        'class="mb-12 border-none"><div><button data-testid="add-review-button">'
        "Add My Review</button></div></div>",
    )
    adapter, _ = source(
        {
            GAME_PATH: GAME_HTML,
            GAME_PATH + "critic-reviews/?platform=pc": _reviews("critic", "PC", 93),
            GAME_PATH + "user-reviews/?platform=pc": _reviews("user", "PC", 8.7),
            GAME_PATH + "critic-reviews/?platform=nintendo-switch-2": _reviews(
                "critic", "Nintendo Switch 2", None
            ),
            GAME_PATH + "user-reviews/?platform=nintendo-switch-2": unrated,
        }
    )
    switch = asyncio.run(adapter.fetch_game("example"))["platforms"][1]
    assert switch["user_score"] is None
    assert not switch["user_score_error"]


def test_genres_come_from_the_game_details(source):
    game_html = GAME_HTML.replace(
        "</main>",
        """
        <div data-testid="game-details">
          <ul class="c-genreList">
            <li><a href="/browse/game/all/action-rpg/">Action RPG</a></li>
            <li><a href="/browse/game/all/roguelike/">Roguelike</a></li>
            <li>Action RPG</li>
          </ul>
        </div>
        <ul class="c-genreList"><li>Genre from a different section</li></ul></main>
        """,
    )
    adapter, _ = source(
        {
            GAME_PATH: game_html,
            GAME_PATH + "critic-reviews/?platform=pc": _reviews("critic", "PC", 93),
            GAME_PATH + "user-reviews/?platform=pc": _reviews("user", "PC", 8.7),
            GAME_PATH + "critic-reviews/?platform=nintendo-switch-2": _reviews(
                "critic", "Nintendo Switch 2", None
            ),
            GAME_PATH + "user-reviews/?platform=nintendo-switch-2": _reviews(
                "user", "Nintendo Switch 2", None
            ),
        }
    )
    data = asyncio.run(adapter.fetch_game("example"))
    assert data["genres"] == ["Action RPG", "Roguelike"]
    assert data["related_slugs"] == ["related"]
    assert "series" not in data


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (
            json.dumps(
                [
                    {"type": 4, "slug": 5, "id": 6},
                    {"type": 4, "slug": 7, "id": 8},
                    {"type": 9, "slug": 5, "id": 8},
                    {"type": 4, "slug": 5, "id": 6},
                    "game-title",
                    "example",
                    1300745108,
                    "related",
                    1300001111,
                    "movie",
                ]
            ),
            "1300745108",
        ),
        (
            json.dumps(
                [
                    {"type": 2, "slug": 3, "id": 4},
                    {"type": 2, "slug": 3, "id": 5},
                    "game-title",
                    "example",
                    1300745108,
                    1300001111,
                ]
            ),
            None,
        ),
        ('[{"type":1,"slug":2,"id":-1},"game-title","example",1300745108]', None),
        ('[{"type":1,"slug":2,"id":9},"game-title","example",1300745108]', None),
        ('[{"type":true,"slug":2,"id":3},"game-title","example",1300745108]', None),
        ('[{"type":1,"slug":2,"id":3},"game-title","example",true]', None),
        ('[{"type":1,"slug":2,"id":3},"game-title","example-deluxe",1300745108]', None),
        ('{"type":"game-title","slug":"example","id":1300745108}', None),
        ("[invalid", None),
    ],
)
def test_source_id_requires_matching_nuxt_record(source, payload, expected):
    adapter, _ = source(
        {
            GAME_PATH: GAME_HTML + f'<script id="__NUXT_DATA__">{payload}</script>',
            GAME_PATH + "critic-reviews/?platform=pc": _reviews("critic", "PC", 93),
            GAME_PATH + "user-reviews/?platform=pc": _reviews("user", "PC", 8.7),
            GAME_PATH + "critic-reviews/?platform=nintendo-switch-2": _reviews(
                "critic", "Nintendo Switch 2", None
            ),
            GAME_PATH + "user-reviews/?platform=nintendo-switch-2": _reviews(
                "user", "Nintendo Switch 2", None
            ),
        }
    )
    card = asyncio.run(adapter.fetch_game("example"))
    assert card["title"] == "Example"
    assert card["platforms"][0]["metascore"] == 93
    if expected is None:
        assert "source_id" not in card
    else:
        assert card["source_id"] == expected


@pytest.mark.parametrize(
    ("trailer", "hero_link", "offers", "expected"),
    [
        (
            {"embedUrl": "https://cdn.jwplayer.com/players/example.html"},
            "https://store.steampowered.com/app/123/",
            {"url": "https://store.steampowered.com/app/123/"},
            "https://cdn.jwplayer.com/players/example.html",
        ),
        (
            None,
            "https://store.steampowered.com/app/123/Example/",
            None,
            "https://store.steampowered.com/app/123/Example/",
        ),
        (
            None,
            None,
            {"url": "https://store.steampowered.com/app/123"},
            "https://store.steampowered.com/app/123",
        ),
        (
            None,
            None,
            [
                {"url": "https://store.steampowered.com/search/?term=Example"},
                {"url": "//store.steampowered.com/app/123/"},
            ],
            "https://store.steampowered.com/app/123/",
        ),
        (
            None,
            "https://store.steampowered.com.example/app/123/",
            {"url": "https://store.steampowered.com/app/example/"},
            None,
        ),
        (None, None, None, None),
    ],
)
def test_video_url_prefers_trailer_or_explicit_steam_app(
    trailer, hero_link, offers, expected
):
    document = BeautifulSoup(GAME_HTML, "html.parser")
    game_schema = document.select_one('script[type="application/ld+json"]')
    game_schema.string = json.dumps(
        {
            "@type": "VideoGame",
            "url": "https://www.metacritic.com/game/example/",
            "trailer": trailer,
            "offers": offers,
        }
    )
    recommendation = document.new_tag("script", type="application/ld+json")
    recommendation.string = json.dumps(
        {
            "@type": "VideoGame",
            "url": "https://www.metacritic.com/game/related/",
            "offers": {"url": "https://store.steampowered.com/app/456/"},
        }
    )
    game_schema.insert_before(recommendation)
    related = document.select_one('[data-testid="carousel-products"]')
    related.append(
        document.new_tag("a", href="https://store.steampowered.com/app/456/")
    )
    if hero_link:
        hero = document.select_one('[data-testid="product-hero"]')
        hero.append(document.new_tag("a", href=hero_link))

    game, _ = parse_game(document, {}, "example")
    assert game["video_url"] == expected
