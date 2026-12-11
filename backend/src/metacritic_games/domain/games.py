from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from math import isfinite
import re
from typing import Literal

EnrichmentStatus = Literal["pending", "ready", "unavailable", "error"]
EnrichmentKind = Literal["critic_reviews", "user_reviews", "letsplay"]

ENRICHMENTS: tuple[EnrichmentKind, ...] = ("critic_reviews", "user_reviews", "letsplay")
OPTIONAL_FIELDS = ("developer", "description", "cover_url", "video_url", "source_url")


def normalize_slug(value: str) -> str:
    slug = value.strip().strip("/").casefold()
    if not slug or "/" in slug:
        raise ValueError("Invalid game slug")
    return slug


def optional_text(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Expected text")
    return value.strip() or None


def required_text(value: object) -> str:
    text = optional_text(value)
    if text is None:
        raise ValueError("Expected non-empty text")
    return text


def score(value: object, maximum: int) -> int | float | None:
    if value is None:
        return None
    if type(value) not in (int, float) or not 0 <= value <= maximum or not isfinite(value):
        raise ValueError("Score is outside its scale")
    if maximum == 100:
        if int(value) != value:
            raise ValueError("Expected a whole Metascore")
        return int(value)
    return float(value)


@dataclass(frozen=True)
class Platform:
    name: str
    metascore: int | None
    user_score: float | None
    metascore_error: bool
    user_score_error: bool

    @classmethod
    def from_source(cls, data: dict) -> "Platform":
        return cls(
            name=required_text(data["name"]),
            metascore=score(data.get("metascore"), 100),
            user_score=score(data.get("user_score"), 10),
            metascore_error=bool(data.get("metascore_error")),
            user_score_error=bool(data.get("user_score_error")),
        )


@dataclass(frozen=True)
class SourceGame:
    slug: str
    source_id: str | None
    title: str
    fields: dict[str, str | None]
    platforms: tuple[Platform, ...]
    critic_reviews: list[str] | None
    user_reviews: list[str] | None
    related_slugs: tuple[str, ...] | None
    genres: tuple[str, ...] | None
    series: str | None

    @classmethod
    def from_source(cls, data: dict) -> "SourceGame":
        platforms = tuple(Platform.from_source(row) for row in data["platforms"])
        critic_reviews = review_texts(data.get("critic_reviews", []))
        user_reviews = review_texts(data.get("user_reviews", []))
        critic_error = data.get("critic_reviews_error") or any(p.metascore_error for p in platforms)
        user_error = data.get("user_reviews_error") or any(p.user_score_error for p in platforms)
        genres = data.get("genres", data.get("genre"))
        if isinstance(genres, str):
            genres = [genres]
        return cls(
            slug=normalize_slug(data["slug"]),
            source_id=optional_text(data.get("source_id")),
            title=required_text(data["title"]),
            fields={
                name: optional_text(data[name]) for name in OPTIONAL_FIELDS if name in data
            },
            platforms=platforms,
            critic_reviews=None if not critic_reviews and critic_error else critic_reviews,
            user_reviews=None if not user_reviews and user_error else user_reviews,
            related_slugs=(
                tuple(dict.fromkeys(normalize_slug(slug) for slug in data["related_slugs"]))
                if "related_slugs" in data
                else None
            ),
            genres=tuple(review_texts(genres)) if genres is not None else None,
            series=optional_text(data.get("series")),
        )


def review_texts(values: list[str]) -> list[str]:
    if not isinstance(values, list):
        raise ValueError("Expected a list of reviews")
    return list(dict.fromkeys(text for value in values if (text := optional_text(value))))


@dataclass(frozen=True)
class Letsplay:
    url: str | None
    title: str | None
    summary: str | None
    status: EnrichmentStatus


def average_rating(platforms: tuple[Platform, ...]) -> float | None:
    scores = []
    for platform in platforms:
        if platform.metascore is not None:
            scores.append(Decimal(platform.metascore) / 10)
        if platform.user_score is not None:
            scores.append(Decimal(str(platform.user_score)))
    if not scores:
        return None
    return float((sum(scores) / len(scores)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def metascore_average(platforms: tuple[Platform, ...], platform_name: str | None = None) -> Decimal | None:
    scores = [
        platform.metascore for platform in platforms
        if platform.metascore is not None
        and (platform_name is None or platform.name.casefold() == platform_name)
    ]
    return Decimal(sum(scores)) / len(scores) if scores else None


@dataclass(frozen=True)
class GameSummary:
    slug: str
    title: str
    developer: str | None
    cover_url: str | None
    platforms: tuple[Platform, ...]
    updated_at: str

    @property
    def rating(self) -> float | None:
        return average_rating(self.platforms)

    def catalog_score(self, platform_name: str | None = None) -> Decimal | None:
        return metascore_average(self.platforms, platform_name)


@dataclass(frozen=True)
class Game:
    slug: str
    title: str
    developer: str | None
    description: str | None
    cover_url: str | None
    video_url: str | None
    source_url: str | None
    platforms: tuple[Platform, ...]
    critic_summary: str | None
    user_summary: str | None
    letsplay: Letsplay | None
    review_status: EnrichmentStatus
    critic_review_status: EnrichmentStatus
    user_review_status: EnrichmentStatus
    updated_at: str

    @property
    def rating(self) -> float | None:
        return average_rating(self.platforms)

    def catalog_score(self, platform_name: str | None = None) -> Decimal | None:
        return metascore_average(self.platforms, platform_name)


@dataclass(frozen=True)
class RelatedGame:
    slug: str
    title: str


@dataclass(frozen=True)
class GameIdentity:
    slug: str
    title: str
    developer: str | None
    genres: tuple[str, ...]
    series: str | None

    @property
    def series_key(self) -> str:
        if self.series:
            return self.series.casefold()
        base = re.split(r"\s*[:–—]\s*", self.title, maxsplit=1)[0].casefold()
        return re.sub(r"\s+(?:[0-9]+|ii|iii|iv|vi|vii|viii|ix|x|v)$", "", base).strip()

    def relevance(self, other: "GameIdentity") -> tuple[bool, bool, int]:
        series = self.series_key
        same_series = len(series) >= 4 and series == other.series_key
        same_developer = bool(
            self.developer and other.developer
            and self.developer.casefold() == other.developer.casefold()
        )
        shared_genres = {genre.casefold() for genre in self.genres} & {
            genre.casefold() for genre in other.genres
        }
        return same_series, same_developer, len(shared_genres)
