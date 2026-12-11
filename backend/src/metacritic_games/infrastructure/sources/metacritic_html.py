import json
import re
from urllib.parse import parse_qs, urljoin, urlsplit

from bs4 import Tag

METACRITIC_URL = "https://www.metacritic.com"
_GAME_PATH = re.compile(r"/game/([a-z0-9][a-z0-9-]*)/?")
_PLATFORM_SLUG = re.compile(r"[a-z0-9][a-z0-9-]*")
_PLATFORM_ICON = '[class*="i-mc-platform:"][title]'


class MetacriticSourceError(RuntimeError):
    pass


def _id(name: str) -> str:
    return f'[data-testid="{name}"]'


def _text(node: Tag | None) -> str:
    return " ".join(node.get_text(" ", strip=True).split()) if node is not None else ""


def _url(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    result = urljoin(METACRITIC_URL, value)
    parsed = urlsplit(result)
    return result if parsed.scheme in {"http", "https"} and parsed.hostname else None


def game_slugs(section: Tag) -> list[str]:
    slugs = []
    for link in section.select("a[href]"):
        url = urlsplit(urljoin(METACRITIC_URL, link["href"]))
        match = _GAME_PATH.fullmatch(url.path)
        if match and url.hostname in {"www.metacritic.com", "metacritic.com"}:
            slugs.append(match[1])
    return list(dict.fromkeys(slugs))


def _platform_slug(url: str) -> str:
    match = parse_qs(urlsplit(url).query).get("platform", [])
    return match[0] if len(match) == 1 and _PLATFORM_SLUG.fullmatch(match[0]) else ""


def _platform_name(node: Tag) -> str:
    icon = node.select_one(_PLATFORM_ICON)
    if icon:
        return " ".join(icon["title"].split())
    return _text(node.select_one(".game-platform-logo__text"))


def _score(node: Tag | None, kind: str) -> int | float | None:
    text = _text(node)
    if text.casefold() == "tbd":
        return None
    pattern, maximum = (
        (r"[0-9]{1,3}", 100) if kind == "critic" else (r"[0-9]{1,2}(?:\.[0-9]+)?", 10)
    )
    if re.fullmatch(pattern, text):
        value = int(text) if kind == "critic" else float(text)
        if value <= maximum:
            return value
    raise MetacriticSourceError(f"Unrecognized {kind} score")


def _platforms(document: Tag, hero: Tag) -> list[dict]:
    platforms = {}
    for card in document.select(_id("product-score-card")):
        # Unrated versions render as divs and keep their URL in Nuxt's "to" attribute.
        slug = _platform_slug(card.get("href") or card.get("to") or "")
        name = _platform_name(card)
        if not slug or not name:
            raise MetacriticSourceError(
                "Unable to identify a platform in All Platforms"
            )
        platforms[slug] = {
            "slug": slug,
            "name": name,
            "metascore": _score(card.select_one(".c-siteReviewScore"), "critic"),
            "user_score": None,
            "metascore_error": False,
            "user_score_error": False,
        }

    if not platforms:
        raise MetacriticSourceError("No platforms on Metacritic game page")

    # The hero shows one selected platform. Its scores may be useful if a review request fails.
    selected_name = _platform_name(hero)
    for kind, label, key in (
        ("critic", "metascore", "metascore"),
        ("user", "user score", "user_score"),
    ):
        for box in hero.select(_id("product-score")):
            if _text(box.select_one(_id("global-score-header"))).casefold() != label:
                continue
            link = box.select_one(_id("global-score-review-count-link"))
            slug = _platform_slug(link.get("href", "")) if link else ""
            if slug:
                platform = platforms.get(slug)
            else:
                platform = next(
                    (p for p in platforms.values() if p["name"] == selected_name), None
                )
            score_node = box.select_one(
                f"{_id('global-score-value')}, {_id('global-score-tbd')}"
            )
            if platform is not None and score_node is not None:
                value = _score(score_node, kind)
                if value is not None:
                    platform[key] = value
    return list(platforms.values())


def _video_game(document: Tag, slug: str, title: str) -> dict:
    possible = []
    for script in document.select('script[type="application/ld+json"]'):
        if script.find_parent(attrs={"data-testid": "carousel-products"}):
            continue
        try:
            item = json.loads(script.string or "")
        except ValueError:
            continue
        if not isinstance(item, dict) or item.get("@type") != "VideoGame":
            continue
        if "url" not in item:
            if item.get("name", title) == title:
                possible.append(item)
            continue
        try:
            url = urlsplit(_url(item["url"]) or "")
        except ValueError:
            continue
        if (
            url.hostname in {"www.metacritic.com", "metacritic.com"}
            and url.path.rstrip("/") == f"/game/{slug}"
        ):
            return item
    return possible[0] if len(possible) == 1 else {}


def _steam_url(value: object) -> str | None:
    try:
        url = urlsplit(_url(value) or "")
    except ValueError:
        return None
    if url.netloc.casefold() == "store.steampowered.com" and re.match(
        r"/app/[0-9]+(?:/|$)", url.path
    ):
        return url._replace(scheme="https").geturl()
    return None


def _steam_app(hero: Tag, structured: dict) -> str | None:
    for link in hero.select("a[href]"):
        if link.find_parent(attrs={"data-testid": "carousel-products"}):
            continue
        if url := _steam_url(link["href"]):
            return url

    offers = structured.get("offers")
    if not isinstance(offers, list):
        offers = [offers]
    return next(
        (
            url
            for offer in offers
            if isinstance(offer, dict) and (url := _steam_url(offer.get("url")))
        ),
        None,
    )


def _genres(document: Tag, structured: dict) -> list[str]:
    # Read the complete genre row when present. JSON-LD often carries just one genre.
    links = document.select(f"{_id('game-details')} .c-genreList li")
    values = [_text(item) for item in links]
    if not values:
        genre = structured.get("genre")
        values = genre if isinstance(genre, list) else [genre]
    return list(
        dict.fromkeys(
            value.strip()
            for value in values
            if isinstance(value, str) and value.strip()
        )
    )


def _nuxt_value(payload: list, index: object) -> object:
    if type(index) is int and 0 <= index < len(payload):
        return payload[index]
    return None


def _source_id(document: Tag, slug: str) -> str | None:
    script = document.select_one("script#__NUXT_DATA__")
    if script is None:
        return None
    try:
        payload = json.loads(script.string or "")
    except ValueError:
        return None
    if not isinstance(payload, list):
        return None

    ids = set()
    for item in payload:
        if not isinstance(item, dict):
            continue
        if (
            _nuxt_value(payload, item.get("type")) != "game-title"
            or _nuxt_value(payload, item.get("slug")) != slug
        ):
            continue
        product_id = _nuxt_value(payload, item.get("id"))
        if type(product_id) is not int or product_id <= 0:
            return None
        ids.add(product_id)

    # The same title can appear in the main payload and in recommendations.
    return str(next(iter(ids))) if len(ids) == 1 else None


def parse_game(document: Tag, metadata: dict, slug: str) -> tuple[dict, list[dict]]:
    hero = document.select_one(f"main {_id('product-hero')}")
    title = _text(hero.select_one("h1")) if hero else ""
    if not title:
        raise MetacriticSourceError(f"Unable to read game card for {slug}")
    structured = _video_game(document, slug, title)
    trailer = structured.get("trailer")
    video_url = (
        (_url(trailer.get("embedUrl")) or _url(trailer.get("contentUrl")))
        if isinstance(trailer, dict)
        else None
    )
    cover = hero.select_one(
        f"{_id('featured-image')} img, img{_id('featured-trailer-poster')}"
    )
    label = hero.find("span", string="Summary")
    excerpt = label.find_next_sibling("span") if label else None
    if excerpt:
        for button in excerpt.select("button"):
            button.decompose()
    developer = (
        _text(hero.select_one(_id("hero-summary-developer")))
        .removeprefix("Developer:")
        .strip()
    )
    related = next(
        (
            section
            for section in document.select(_id("carousel-products"))
            if _text(section.select_one("h2")) == "Related Games"
        ),
        None,
    )
    game = {
        "slug": slug,
        "title": title,
        "developer": developer or None,
        "description": structured.get("description") or _text(excerpt) or None,
        "cover_url": (
            _url(structured.get("image"))
            or _url(metadata.get("ogImage"))
            or (_url(cover.get("src")) if cover else None)
        ),
        "video_url": video_url or _steam_app(hero, structured),
        "source_url": f"{METACRITIC_URL}/game/{slug}/",
        "genres": _genres(document, structured),
        "related_slugs": [item for item in game_slugs(related) if item != slug]
        if related
        else [],
    }
    source_id = _source_id(document, slug)
    if source_id is not None:
        game["source_id"] = source_id
    return game, _platforms(document, hero)


def parse_reviews(
    document: Tag, slug: str, platform: str, kind: str
) -> tuple[int | float | None, list[str]]:
    heading = document.select_one("main h1")
    platform_label = document.select_one(_id("subpage-header-platform"))
    overview = document.select_one(_id("score-card-overview"))
    title_suffix = f" {kind.title()} Reviews"
    if not heading or not _text(heading).endswith(title_suffix) or overview is None:
        raise MetacriticSourceError(f"Unable to read {kind} reviews")
    if _text(platform_label).casefold() != platform.casefold():
        raise MetacriticSourceError(
            f"Expected {platform} reviews, got {_text(platform_label)!r}"
        )
    if slug not in game_slugs(heading.parent.parent):
        raise MetacriticSourceError("Reviews link to a different game")

    score_node = overview.select_one(".c-siteReviewScore")
    if score_node is not None:
        value = _score(score_node, kind)
    elif "border-none" in overview.get("class", []):
        # Unrated versions keep this variant even with reviews or an Add My Review button.
        value = None
    else:
        raise MetacriticSourceError(f"Unable to read the {kind} score overview")
    reviews = []
    for quote in document.select(
        f"{_id('product-reviews')} {_id('review-quote-text')}"
    ):
        text = _text(quote)
        if text and not text.startswith("[SPOILER ALERT:"):
            reviews.append(text)
    return value, reviews
