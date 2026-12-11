"""Проверка уже собранного каталога через публичный API сайта."""

import argparse
import json
from decimal import Decimal, ROUND_HALF_UP
from urllib.parse import quote, urlencode
from urllib.request import urlopen


def verify(base_url: str) -> None:
    def get(path: str, **params):
        query = "?" + urlencode(params) if params else ""
        with urlopen(base_url.rstrip("/") + "/api/" + path + query, timeout=30) as response:
            return json.load(response)

    get("health")
    listing = get("games")
    by_slug = {game["slug"]: game for game in listing["items"]}
    assert by_slug, "Сначала дождитесь публикации первой карточки."
    assert len(by_slug) == len(listing["items"]), "В каталоге повторяются игры."
    for slug in by_slug:
        game = get("games/" + quote(slug, safe=""))
        scores = []
        for platform in game["platforms"]:
            critic, user = platform["metascore"], platform["user_score"]
            if critic is not None:
                assert 0 <= critic <= 100, slug
                scores.append(Decimal(str(critic)) / 10)
            if user is not None:
                assert 0 <= user <= 10, slug
                scores.append(Decimal(str(user)))
        expected = (sum(scores) / len(scores)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP) if scores else None
        actual = game["rating"]
        assert (Decimal(str(actual)) if actual is not None else None) == expected, slug
        for related in game["related"]:
            assert related["slug"] != slug, slug
            assert get("games/" + quote(related["slug"], safe=""))["title"] == related["title"]

    example = next(iter(by_slug.values()))
    found = get("games", q=example["title"])["items"]
    assert any(game["slug"] == example["slug"] for game in found), example["title"]
    for platform in listing["platforms"]:
        rows = get("games", platform=platform, sort="rating")["items"]
        assert rows, platform
        scores = []
        for row in rows:
            version = next(p for p in row["platforms"] if p["name"] == platform)
            assert version["metascore"] == row["catalog_score"], row["slug"]
            if row["catalog_score"] is not None:
                scores.append(row["catalog_score"])
        assert scores == sorted(scores, reverse=True), platform
    status = get("status")
    assert status["workers"], "API не вернул статусы воркеров."
    print(f"Проверены игры: {len(by_slug)}, платформы: {len(listing['platforms'])}, воркеры: {len(status['workers'])}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url", help="Адрес Nuxt-сайта или FastAPI")
    verify(parser.parse_args().base_url)
