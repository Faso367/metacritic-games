import json
from collections.abc import Callable
from datetime import UTC, datetime
from sqlite3 import Connection
from time import time

from metacritic_games.domain.games import (
    EnrichmentKind,
    EnrichmentStatus,
    SourceGame,
)
from metacritic_games.domain.runs import (
    MAX_CONSECUTIVE_FAILURES,
    CollectionWork,
    DiscoveryWork,
    EnrichmentWork,
)

from .database import Database


_PENDING_ENRICHMENT = """SELECT slug, generation, payload FROM enrichments
    WHERE kind = ? AND status = 'pending' ORDER BY queued_at, rowid LIMIT 1"""


def _timestamp(now: float) -> str:
    return datetime.fromtimestamp(now, UTC).isoformat()


def _finish_run(connection: Connection, run_id: int, reason: str | None = None) -> None:
    connection.execute(
        """UPDATE runs
           SET status = CASE WHEN processed >= target OR failures = 0 THEN 'completed' ELSE 'error' END,
               error = CASE WHEN ? IS NOT NULL
                            THEN CASE WHEN error IS NULL THEN ? ELSE error || '. ' || ? END
                            ELSE error END,
               error_code = CASE WHEN ? IS NOT NULL THEN 'consecutive_failures' ELSE error_code END
           WHERE id = ?""",
        (reason, reason, reason, reason, run_id),
    )


def _resolve_game_slug(connection: Connection, requested_slug: str, game: SourceGame) -> str:
    if game.source_id is not None:
        identified = connection.execute(
            "SELECT slug FROM games WHERE source_id = ?", (game.source_id,),
        ).fetchone()
        if identified is not None:
            return identified["slug"]

    known = connection.execute(
        """SELECT games.slug, games.source_id
           FROM game_source_slugs AS aliases
           JOIN games ON games.slug = aliases.game_slug
           WHERE aliases.source_slug IN (?, ?)
           ORDER BY aliases.source_slug = ? DESC LIMIT 1""",
        (game.slug, requested_slug, game.slug),
    ).fetchone()
    if known is not None and (game.source_id is None or known["source_id"] is None):
        return known["slug"]

    slug = game.slug
    suffix = 2
    while connection.execute("SELECT 1 FROM games WHERE slug = ?", (slug,)).fetchone():
        slug = f"{game.slug}-{suffix}"
        suffix += 1
    return slug


def _save_game(connection: Connection, slug: str, game: SourceGame, now: float) -> None:
    fields = {"title": game.title, "updated_at": _timestamp(now), **game.fields}
    if game.source_id is not None:
        fields["source_id"] = game.source_id
    if game.related_slugs is not None:
        fields["related_slugs"] = json.dumps(game.related_slugs)
    if game.genres is not None:
        fields["genres"] = json.dumps(game.genres)
    if game.series is not None:
        fields["series"] = game.series
    names = ", ".join(fields)
    values = ", ".join("?" for _ in fields)
    assignments = ", ".join(f"{name} = excluded.{name}" for name in fields)
    connection.execute(
        f"""INSERT INTO games(slug, {names}) VALUES (?, {values})
            ON CONFLICT(slug) DO UPDATE SET {assignments}""",
        (slug, *fields.values()),
    )
    for platform in game.platforms:
        connection.execute(
            """INSERT INTO platforms(
                   slug, name_key, name, metascore, user_score, metascore_error, user_score_error
               ) VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(slug, name_key) DO UPDATE SET
                   name = excluded.name,
                   metascore_error = excluded.metascore_error,
                   user_score_error = excluded.user_score_error,
                   metascore = CASE WHEN excluded.metascore_error THEN platforms.metascore
                                    ELSE excluded.metascore END,
                   user_score = CASE WHEN excluded.user_score_error THEN platforms.user_score
                                     ELSE excluded.user_score END""",
            (
                slug, platform.name.casefold(), platform.name, platform.metascore,
                platform.user_score, platform.metascore_error, platform.user_score_error,
            ),
        )
    for kind, reviews in (("critic_reviews", game.critic_reviews), ("user_reviews", game.user_reviews)):
        status = "error" if reviews is None else "pending" if reviews else "unavailable"
        _enqueue_enrichment(connection, slug, kind, reviews, status, now)
    _enqueue_enrichment(connection, slug, "letsplay", game.title, "pending", now)


def _enqueue_enrichment(
    connection: Connection,
    slug: str,
    kind: EnrichmentKind,
    payload: list[str] | str | None,
    status: EnrichmentStatus,
    now: float,
) -> None:
    serialized = json.dumps(payload, ensure_ascii=False)
    connection.execute(
        """INSERT INTO enrichments(slug, kind, generation, payload, queued_at, status)
           VALUES (?, ?, 1, ?, ?, ?)
           ON CONFLICT(slug, kind) DO UPDATE SET
               generation = enrichments.generation + 1,
               payload = excluded.payload,
               queued_at = excluded.queued_at,
               status = excluded.status,
               result = CASE WHEN excluded.status = 'unavailable' THEN NULL
                             ELSE enrichments.result END
           WHERE enrichments.payload <> excluded.payload
              OR enrichments.status = 'error'
              OR (excluded.kind = 'letsplay' AND enrichments.status <> 'pending')""",
        (slug, kind, serialized, now, status),
    )


def _advance_item(
    connection: Connection,
    work: CollectionWork,
    state: str,
    canonical_slug: str | None = None,
) -> None:
    connection.execute(
        "UPDATE discovered_games SET state = ?, canonical_slug = ? WHERE id = ?",
        (state, canonical_slug, work.item_id),
    )
    if state == "duplicate":
        return
    run = connection.execute(
        """UPDATE runs SET processed = processed + ?, failures = failures + ?,
               consecutive_failures = CASE WHEN ? THEN consecutive_failures + 1 ELSE 0 END,
               error = CASE WHEN ? THEN 'Game fetch failed: ' || (failures + 1) ELSE error END,
               error_code = CASE WHEN ? THEN 'game_fetch_failed' ELSE error_code END
           WHERE id = ?
           RETURNING processed, consecutive_failures, target""",
        (
            int(state == "done"), int(state == "error"), state == "error",
            state == "error", state == "error", work.run_id,
        ),
    ).fetchone()
    if run["processed"] >= run["target"]:
        _finish_run(connection, work.run_id)
    elif run["consecutive_failures"] >= MAX_CONSECUTIVE_FAILURES:
        _finish_run(
            connection, work.run_id,
            f"Stopped after {MAX_CONSECUTIVE_FAILURES} consecutive fetch failures",
        )


class SQLiteWork:
    def __init__(self, database: Database, clock: Callable[[], float] = time) -> None:
        self.database = database
        self.clock = clock

    def _claim(
        self, connection: Connection, name: str, token: str, lease_seconds: float, game: str | None,
    ) -> bool:
        now = self.clock()
        updated = connection.execute(
            """INSERT INTO worker_leases(name, token, expires_at, game) VALUES (?, ?, ?, ?)
               ON CONFLICT(name) DO UPDATE SET token = excluded.token,
                                              expires_at = excluded.expires_at,
                                              game = excluded.game
               WHERE worker_leases.expires_at <= ?""",
            (name, token, now + lease_seconds, game, now),
        )
        return updated.rowcount == 1

    def _owns_lease(self, connection: Connection, name: str, token: str) -> bool:
        return connection.execute(
            "SELECT 1 FROM worker_leases WHERE name = ? AND token = ? AND expires_at > ?",
            (name, token, self.clock()),
        ).fetchone() is not None

    def renew_lease(self, name: str, token: str, lease_seconds: float) -> bool:
        with self.database.connect(write=True) as connection:
            now = self.clock()
            updated = connection.execute(
                """UPDATE worker_leases SET expires_at = ?
                   WHERE name = ? AND token = ? AND expires_at > ?""",
                (now + lease_seconds, name, token, now),
            )
            return updated.rowcount == 1

    def release_lease(self, name: str, token: str) -> None:
        with self.database.connect(write=True) as connection:
            connection.execute("DELETE FROM worker_leases WHERE name = ? AND token = ?", (name, token))

    def claim_collection(
        self, token: str, lease_seconds: float,
    ) -> CollectionWork | DiscoveryWork | None:
        with self.database.connect(write=True) as connection:
            run = connection.execute(
                """SELECT runs.id, runs.day, days.next_page, days.exhausted FROM runs
                   JOIN discovery_days AS days ON days.day = runs.day
                   WHERE runs.status IN ('queued', 'running')"""
            ).fetchone()
            if run is None:
                return None
            item = connection.execute(
                """SELECT id, slug FROM discovered_games WHERE day = ? AND state = 'queued'
                   ORDER BY id LIMIT 1""",
                (run["day"],),
            ).fetchone()
            if item is None and run["exhausted"]:
                _finish_run(connection, run["id"])
                return None
            if not self._claim(connection, "catalog", token, lease_seconds, item["slug"] if item else None):
                return None
            connection.execute("UPDATE runs SET status = 'running' WHERE id = ?", (run["id"],))
            if item is None:
                return DiscoveryWork(run["id"], run["day"], run["next_page"])
            connection.execute("UPDATE discovered_games SET run_id = ? WHERE id = ?", (run["id"], item["id"]))
            return CollectionWork(run["id"], item["id"], item["slug"])

    def record_discovery(self, token: str, work: DiscoveryWork, slugs: list[str]) -> None:
        with self.database.connect(write=True) as connection:
            if not self._owns_lease(connection, "catalog", token):
                return
            connection.executemany(
                "INSERT OR IGNORE INTO discovered_games(day, slug) VALUES (?, ?)",
                ((work.day, slug) for slug in slugs),
            )
            connection.execute(
                "UPDATE discovery_days SET next_page = ?, exhausted = ? WHERE day = ?",
                (work.page + 1, int(work.page > 0 and not slugs), work.day),
            )

    def fail_discovery(self, token: str, work: DiscoveryWork) -> None:
        with self.database.connect(write=True) as connection:
            if not self._owns_lease(connection, "catalog", token):
                return
            reason = f"Discovery failed on page {work.page}"
            connection.execute(
                """UPDATE runs SET status = 'error',
                       error = CASE WHEN error IS NULL THEN ? ELSE error || '. ' || ? END,
                       error_code = 'discovery_failed'
                   WHERE id = ?""",
                (reason, reason, work.run_id),
            )

    def record_game(self, token: str, work: CollectionWork, game: SourceGame) -> None:
        with self.database.connect(write=True) as connection:
            if not self._owns_lease(connection, "catalog", token):
                return
            slug = _resolve_game_slug(connection, work.slug, game)
            duplicate = connection.execute(
                """SELECT 1 FROM discovered_games
                   WHERE day = (SELECT day FROM discovered_games WHERE id = ?)
                     AND canonical_slug = ? AND state = 'done'""",
                (work.item_id, slug),
            ).fetchone()
            if duplicate is None:
                _save_game(connection, slug, game, self.clock())
            elif game.source_id is not None:
                connection.execute(
                    "UPDATE games SET source_id = ? WHERE slug = ? AND source_id IS NULL",
                    (game.source_id, slug),
                )
            connection.executemany(
                """INSERT INTO game_source_slugs(source_slug, game_slug) VALUES (?, ?)
                   ON CONFLICT(source_slug) DO UPDATE SET game_slug = excluded.game_slug""",
                ((alias, slug) for alias in dict.fromkeys((work.slug, game.slug))),
            )
            _advance_item(connection, work, "done" if duplicate is None else "duplicate", slug)

    def fail_game(self, token: str, work: CollectionWork) -> None:
        with self.database.connect(write=True) as connection:
            if self._owns_lease(connection, "catalog", token):
                _advance_item(connection, work, "error")

    def claim_enrichment(
        self, kind: EnrichmentKind, token: str, lease_seconds: float,
    ) -> EnrichmentWork | None:
        # Fast path: a read-only probe keeps the per-second worker poll from
        # taking a write transaction when the queue is empty.
        with self.database.connect() as connection:
            row = connection.execute(_PENDING_ENRICHMENT, (kind,)).fetchone()
        if row is None:
            return None
        with self.database.connect(write=True) as connection:
            # Re-check inside the write transaction: the row may have been
            # claimed or re-queued since the probe.
            row = connection.execute(_PENDING_ENRICHMENT, (kind,)).fetchone()
            if row is None:
                return None
            if not self._claim(connection, kind, token, lease_seconds, row["slug"]):
                return None
            return EnrichmentWork(row["slug"], kind, row["generation"], json.loads(row["payload"]))

    def record_enrichment(
        self,
        token: str,
        work: EnrichmentWork,
        status: EnrichmentStatus,
        result: str | dict[str, str | None] | None,
    ) -> None:
        with self.database.connect(write=True) as connection:
            if not self._owns_lease(connection, work.kind, token):
                return
            updated = connection.execute(
                """UPDATE enrichments SET status = ?,
                       result = CASE WHEN ? = 'error' THEN result ELSE ? END
                   WHERE slug = ? AND kind = ? AND generation = ? AND status = 'pending'""",
                (
                    status, status, json.dumps(result, ensure_ascii=False) if result is not None else None,
                    work.slug, work.kind, work.generation,
                ),
            )
            if updated.rowcount:
                connection.execute(
                    "UPDATE games SET updated_at = ? WHERE slug = ?", (_timestamp(self.clock()), work.slug)
                )
