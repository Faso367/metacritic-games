import json
from collections import defaultdict
from sqlite3 import Connection, Row

from metacritic_games.domain.games import (
    EnrichmentStatus,
    Game,
    GameIdentity,
    GameSummary,
    Letsplay,
    Platform,
)

from .database import Database


def _review_status(critic: EnrichmentStatus, user: EnrichmentStatus) -> EnrichmentStatus:
    for status in ("pending", "error", "ready", "unavailable"):
        if status in (critic, user):
            return status
    return "unavailable"


def _identity(row: Row) -> GameIdentity:
    return GameIdentity(
        row["slug"], row["title"], row["developer"], tuple(json.loads(row["genres"])), row["series"]
    )


def _read_games(connection: Connection, slug: str | None = None) -> tuple[list[Row], list[Game]]:
    where = "" if slug is None else " WHERE slug = ?"
    args = () if slug is None else (slug,)
    rows = connection.execute("SELECT * FROM games" + where, args).fetchall()
    if not rows:
        return [], []
    platforms = defaultdict(list)
    for row in connection.execute(
        "SELECT * FROM platforms" + where + " ORDER BY rowid", args
    ):
        platforms[row["slug"]].append(_platform_from_row(row))

    enrichment = defaultdict(dict)
    for row in connection.execute("SELECT slug, kind, status, result FROM enrichments" + where, args):
        result = json.loads(row["result"]) if row["result"] is not None else None
        enrichment[row["slug"]][row["kind"]] = (row["status"], result)

    games = []
    for row in rows:
        key = row["slug"]
        critic_status, critic = enrichment[key].get("critic_reviews", ("unavailable", None))
        user_status, user = enrichment[key].get("user_reviews", ("unavailable", None))
        video_status, video = enrichment[key].get("letsplay", (None, None))
        video = video or {}
        letsplay = None if video_status is None else Letsplay(
            video.get("url"), video.get("title"), video.get("summary"), video_status
        )
        games.append(Game(
            slug=key,
            title=row["title"],
            developer=row["developer"],
            description=row["description"],
            cover_url=row["cover_url"],
            video_url=row["video_url"],
            source_url=row["source_url"],
            platforms=tuple(platforms[key]),
            critic_summary=critic,
            user_summary=user,
            letsplay=letsplay,
            review_status=_review_status(critic_status, user_status),
            critic_review_status=critic_status,
            user_review_status=user_status,
            updated_at=row["updated_at"],
        ))
    return rows, games


def _platform_from_row(row: Row) -> Platform:
    return Platform(
        name=row["name"],
        metascore=row["metascore"],
        user_score=row["user_score"],
        metascore_error=bool(row["metascore_error"]),
        user_score_error=bool(row["user_score_error"]),
    )


_PLATFORM_COLUMNS = "slug, name, metascore, user_score, metascore_error, user_score_error"


class SQLiteCatalog:
    def __init__(self, database: Database) -> None:
        self.database = database

    def list_game_cards(self) -> tuple[list[GameSummary], list[str]]:
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT slug, title, developer, cover_url, updated_at FROM games"
            ).fetchall()
            platforms: dict[str, list[Platform]] = defaultdict(list)
            names: dict[str, str] = {}
            for row in connection.execute(
                f"SELECT {_PLATFORM_COLUMNS} FROM platforms ORDER BY rowid"
            ):
                platforms[row["slug"]].append(_platform_from_row(row))
                names.setdefault(row["name"].casefold(), row["name"])
            games = [
                GameSummary(
                    slug=row["slug"],
                    title=row["title"],
                    developer=row["developer"],
                    cover_url=row["cover_url"],
                    platforms=tuple(platforms[row["slug"]]),
                    updated_at=row["updated_at"],
                )
                for row in rows
            ]
        return games, [names[key] for key in sorted(names)]

    def get_game(
        self, slug: str
    ) -> tuple[Game, GameIdentity, list[str], list[GameIdentity]] | None:
        with self.database.connect() as connection:
            rows, games = _read_games(connection, slug)
            if not games:
                return None
            row = rows[0]
            candidates = [
                _identity(candidate) for candidate in connection.execute(
                    "SELECT slug, title, developer, genres, series FROM games WHERE slug <> ?", (slug,)
                )
            ]
            related = [
                match["slug"] for match in connection.execute(
                    """SELECT COALESCE(aliases.game_slug, related.value) AS slug
                       FROM json_each(?) AS related
                       LEFT JOIN game_source_slugs AS aliases ON aliases.source_slug = related.value
                       ORDER BY related.key""",
                    (row["related_slugs"],),
                )
            ]
            return games[0], _identity(row), related, candidates

    def check_health(self) -> None:
        with self.database.connect() as connection:
            connection.execute("SELECT slug FROM games LIMIT 1").fetchone()
