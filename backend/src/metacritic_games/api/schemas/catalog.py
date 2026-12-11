from dataclasses import dataclass
from typing import Self

from metacritic_games.application.catalog import CatalogEntry
from metacritic_games.domain.games import EnrichmentStatus, Letsplay, Platform, RelatedGame


@dataclass(frozen=True)
class GameResponse:
    slug: str
    title: str
    developer: str | None
    cover_url: str | None
    platforms: tuple[Platform, ...]
    rating: float | None
    catalog_score: float | None
    updated_at: str

    @classmethod
    def from_entry(cls, entry: CatalogEntry) -> Self:
        game = entry.game
        return cls(
            slug=game.slug,
            title=game.title,
            developer=game.developer,
            cover_url=game.cover_url,
            platforms=game.platforms,
            rating=game.rating,
            catalog_score=entry.display_score,
            updated_at=game.updated_at,
        )


@dataclass(frozen=True)
class GameDetailResponse:
    slug: str
    title: str
    developer: str | None
    description: str | None
    cover_url: str | None
    video_url: str | None
    source_url: str | None
    platforms: tuple[Platform, ...]
    rating: float | None
    catalog_score: float | None
    critic_summary: str | None
    user_summary: str | None
    letsplay: Letsplay | None
    review_status: EnrichmentStatus
    critic_review_status: EnrichmentStatus
    user_review_status: EnrichmentStatus
    updated_at: str
    related: list[RelatedGame]

    @classmethod
    def from_entry(cls, entry: CatalogEntry, related: list[RelatedGame]) -> Self:
        game = entry.game
        return cls(
            slug=game.slug,
            title=game.title,
            developer=game.developer,
            description=game.description,
            cover_url=game.cover_url,
            video_url=game.video_url,
            source_url=game.source_url,
            platforms=game.platforms,
            rating=game.rating,
            catalog_score=entry.display_score,
            critic_summary=game.critic_summary,
            user_summary=game.user_summary,
            letsplay=game.letsplay,
            review_status=game.review_status,
            critic_review_status=game.critic_review_status,
            user_review_status=game.user_review_status,
            updated_at=game.updated_at,
            related=related,
        )


@dataclass(frozen=True)
class GamesResponse:
    items: list[GameResponse]
    platforms: list[str]
