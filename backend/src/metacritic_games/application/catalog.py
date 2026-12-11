from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from metacritic_games.domain.games import Game, GameSummary, RelatedGame, normalize_slug

from .ports import CatalogStore

CatalogSort = Literal["rating", "title", "updated"]
RELATED_LIMIT = 4


@dataclass(frozen=True)
class CatalogEntry:
    game: Game | GameSummary
    score: Decimal | None

    @property
    def display_score(self) -> float | None:
        if self.score is None:
            return None
        return float(self.score.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


class Catalog:
    def __init__(self, store: CatalogStore) -> None:
        self.store = store

    def list_games(
        self, query: str, platform: str, sort: CatalogSort, limit: int | None = None,
    ) -> tuple[list[CatalogEntry], list[str]]:
        games, platforms = self.store.list_game_cards()
        query = query.strip().casefold()
        platform_key = platform.strip().casefold() or None
        entries = [
            CatalogEntry(game, game.catalog_score(platform_key))
            for game in games
            if query in game.title.casefold()
            and (platform_key is None or any(
                item.name.casefold() == platform_key for item in game.platforms
            ))
        ]
        entries.sort(key=lambda entry: (entry.game.title.casefold(), entry.game.slug))
        if sort == "rating":
            entries.sort(key=lambda entry: (entry.score is None, -(entry.score or 0)))
        elif sort == "updated":
            entries.sort(key=lambda entry: entry.game.updated_at, reverse=True)
        if limit is not None:
            entries = entries[:limit]
        return entries, platforms

    def get_game(self, slug: str) -> tuple[CatalogEntry, list[RelatedGame]] | None:
        try:
            slug = normalize_slug(slug)
        except ValueError:
            return None
        result = self.store.get_game(slug)
        if result is None:
            return None
        game, identity, suggested_slugs, candidates = result
        candidates_by_slug = {candidate.slug: candidate for candidate in candidates}
        selected = [
            candidates_by_slug.pop(slug) for slug in suggested_slugs if slug in candidates_by_slug
        ]
        if len(selected) < RELATED_LIMIT:
            ranked = sorted(
                ((identity.relevance(candidate), candidate) for candidate in candidates_by_slug.values()),
                key=lambda entry: (
                    tuple(-part for part in entry[0]), entry[1].title.casefold(), entry[1].slug
                ),
            )
            selected.extend(candidate for relevance, candidate in ranked if any(relevance))
        related = [RelatedGame(item.slug, item.title) for item in selected[:RELATED_LIMIT]]
        return CatalogEntry(game, game.catalog_score()), related

    def check_health(self) -> None:
        self.store.check_health()
