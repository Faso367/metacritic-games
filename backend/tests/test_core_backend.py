import asyncio
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

from metacritic_games.application.processing import Processing
from metacritic_games.application.runs import Runs
from metacritic_games.bootstrap import Settings
from metacritic_games.domain.games import SourceGame
from metacritic_games.domain.runs import CollectionWork, DiscoveryWork, Schedule
from metacritic_games.infrastructure.sqlite.database import Database
from metacritic_games.infrastructure.sqlite.runs import SQLiteRuns
from metacritic_games.infrastructure.sqlite.work import SQLiteWork, _finish_run
from metacritic_games.main import create_app
from metacritic_games.worker import run_worker


class Clock:
    def __init__(self) -> None:
        self.now = datetime.fromisoformat("2026-12-09T23:59:00+05:00").timestamp()

    def __call__(self) -> float:
        return self.now


class Games:
    def __init__(self, pages: dict[int, list[str]]) -> None:
        self.pages = pages
        self.discovered: list[int] = []
        self.fetched: list[str] = []
        self.cards: dict[str, dict] = {}
        self.fetch_errors: set[str] = set()
        self.discovery_errors: set[int] = set()
        self.discovery_failures: dict[int, int] = {}

    async def discover(self, page: int) -> list[str]:
        self.discovered.append(page)
        if self.discovery_failures.get(page, 0) > 0:
            self.discovery_failures[page] -= 1
            raise ConnectionError
        if page in self.discovery_errors:
            raise ConnectionError
        return self.pages.get(page, [])

    async def fetch_game(self, slug: str) -> dict:
        self.fetched.append(slug)
        if slug in self.fetch_errors:
            raise ConnectionError
        return {
            "slug": slug,
            "title": slug.title(),
            "platforms": [{"name": "PC", "metascore": 90, "user_score": 8.5}],
            "critic_reviews": ["critic"],
            "user_reviews": ["user"],
            "related_slugs": [],
            **self.cards.get(slug, {}),
        }


class Enrichment:
    def __init__(self) -> None:
        self.review_calls: list[list[str]] = []
        self.video_started = asyncio.Event()
        self.video_gate: asyncio.Event | None = None
        self.video_error = False

    async def summarize(self, reviews: list[str]) -> str | None:
        self.review_calls.append(reviews)
        return "Summary " + reviews[0]

    async def letsplay(self, title: str) -> dict | None:
        self.video_started.set()
        if self.video_gate is not None:
            await self.video_gate.wait()
        if self.video_error:
            raise ConnectionError
        return {"url": "https://example.test/video", "title": title, "summary": "Video summary"}


class CoreTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.settings = Settings(Path(folder.name) / "catalog.sqlite", schedule_interval_seconds=0)
        self.database = Database(self.settings.db_path)
        self.database.initialize()
        self.clock = Clock()
        self.run_store = SQLiteRuns(self.database)
        self.work = SQLiteWork(self.database, self.clock)
        self.runs = Runs(self.run_store, None, self.clock)
        self.games = Games({0: ["alpha"]})
        self.enrichment = Enrichment()
        self.processing = self.make_processing()
        self.client = TestClient(create_app(self.settings))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def make_processing(self, schedule=None) -> Processing:
        return Processing(self.work, self.run_store, self.games, self.enrichment, schedule, 30, self.clock)

    def quicken_discovery_retries(self) -> list[float]:
        delays: list[float] = []

        async def sleep(delay: float) -> None:
            delays.append(delay)
            # The heartbeat must keep the catalog lease during backoff.
            self.assertIsNone(self.work.claim_collection("intruder", 30))

        self.processing.sleep = sleep
        return delays

    async def collect(self) -> None:
        for _ in range(150):
            if not await self.processing.collect_once():
                return
        self.fail("Collection did not finish")

    async def test_http_status_health_and_concurrent_manual_request(self):
        self.assertEqual(self.client.get("/api/health").json(), {"status": "ok"})
        status = self.client.get("/api/status").json()
        self.assertEqual(set(status), {"run", "workers", "next_run_at"})
        self.assertIsNone(status["run"])
        self.assertIsNone(status["next_run_at"])
        self.assertEqual(
            [worker["name"] for worker in status["workers"]],
            ["catalog", "critic_reviews", "user_reviews", "letsplay"],
        )
        with ThreadPoolExecutor(max_workers=4) as threads:
            results = list(threads.map(lambda _: self.client.post("/api/runs").json(), range(4)))
        self.assertTrue(all(result["run"] == results[0]["run"] for result in results))
        self.assertEqual(results[0]["run"], {
            "id": 1, "status": "queued", "processed": 0, "target": 20,
            "error": None, "failures": 0, "error_code": None,
        })
        await self.processing.collect_once()
        running = self.client.get("/api/status").json()
        self.assertEqual(running["run"]["status"], "running")
        await self.processing.collect_once()
        self.assertEqual(self.client.get("/api/status").json()["run"]["processed"], 1)
        self.assertEqual(self.client.get("/api/games/alpha").json()["review_status"], "pending")
        await self.collect()
        self.assertEqual(self.client.get("/api/status").json()["run"]["status"], "completed")
        self.assertEqual(self.client.get("/api/games/missing").status_code, 404)
        self.assertEqual(self.client.get("/api/games?sort=description").status_code, 422)

    async def test_day_cursor_deduplication_and_midnight(self):
        self.games.pages = {
            0: [f"game-{n:02}" for n in range(18)],
            1: ["GAME-00", *[f"game-{n:02}" for n in range(18, 50)]],
        }
        self.runs.request()
        await self.collect()
        self.assertEqual(self.runs.status().run.processed, 20)
        self.assertEqual(self.games.discovered, [0, 1])

        self.runs.request()
        await self.collect()
        self.assertEqual(self.runs.status().run.processed, 20)
        self.assertEqual(self.games.discovered, [0, 1])
        self.assertEqual(self.games.fetched, [f"game-{n:02}" for n in range(40)])

        self.clock.now += 60
        self.runs.request()
        await self.collect()
        self.assertEqual(self.games.discovered, [0, 1, 0, 1])
        self.assertEqual(self.games.fetched[-20:], self.games.fetched[:20])

    async def test_source_slug_change_preserves_migrated_card_and_deduplicates(self):
        migrations = files("metacritic_games.infrastructure.sqlite").joinpath("migrations")
        legacy_path = self.settings.db_path.with_name("legacy.sqlite")
        with sqlite3.connect(legacy_path) as connection:
            for name in ("001_initial.sql", "002_consecutive_failures.sql"):
                connection.executescript(migrations.joinpath(name).read_text(encoding="utf-8"))
            connection.executescript("""
                PRAGMA user_version = 2;
                INSERT INTO games(slug, title, source_url, updated_at) VALUES
                    ('guns-of-eschaton', 'Guns of Eschaton', 'https://example.test/old', '2026-12-08T12:00Z'),
                    ('other', 'Other Game', NULL, '2026-12-08T12:00Z');
                INSERT INTO platforms VALUES ('guns-of-eschaton', 'pc', 'PC', 77, NULL);
                INSERT INTO enrichments VALUES
                    ('guns-of-eschaton', 'critic_reviews', 1, '["critic"]', 1, 'ready', '"Saved summary"'),
                    ('guns-of-eschaton', 'user_reviews', 1, '["user"]', 1, 'pending', NULL),
                    ('guns-of-eschaton', 'letsplay', 1, '"Guns of Eschaton"', 1, 'ready',
                     '{"url":"https://example.test/letsplay","summary":"Saved letsplay summary"}');
                INSERT INTO discovery_days(day) VALUES ('2026-12-08');
                INSERT INTO runs(day, status, processed, target) VALUES ('2026-12-08', 'completed', 1, 20);
                INSERT INTO discovered_games(day, slug, run_id, state, canonical_slug)
                    VALUES ('2026-12-08', 'older-listing-slug', 1, 'done', 'guns-of-eschaton');
            """)
        database = Database(legacy_path)
        settings = Settings(legacy_path, schedule_interval_seconds=0)
        self.run_store = SQLiteRuns(database)
        self.work = SQLiteWork(database, self.clock)
        self.runs = Runs(self.run_store, None, self.clock)
        self.processing = self.make_processing()

        with TestClient(create_app(settings)) as client:
            migrated = client.get("/api/games/guns-of-eschaton").json()
            self.assertEqual(migrated["critic_summary"], "Saved summary")
            self.assertEqual(migrated["platforms"], [{
                "name": "PC", "metascore": 77, "user_score": None,
                "metascore_error": False, "user_score_error": False,
            }])
            with database.connect() as connection:
                self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 5)
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM games WHERE source_id IS NULL").fetchone()[0], 2)

            self.games.pages[0] = ["older-listing-slug"]
            self.games.cards["older-listing-slug"] = {
                "slug": "guns-title", "source_id": "1300745108", "title": "Guns of Eschaton",
                "source_url": "https://example.test/guns-title",
            }
            self.runs.request()
            await self.collect()

            self.clock.now += 60
            self.games.pages[0] = ["new-source-slug", "guns-title", "other"]
            self.games.cards["new-source-slug"] = {
                "source_id": "1300745108", "title": "Guns of Eschaton",
                "source_url": "https://example.test/new-source-slug",
            }
            self.games.cards["guns-title"] = {"title": "Duplicate listing"}
            self.games.cards["other"] = {"related_slugs": ["new-source-slug", "guns-title"]}
            self.runs.request()
            await self.collect()

            listing = client.get("/api/games").json()["items"]
            self.assertEqual({game["slug"] for game in listing}, {"guns-of-eschaton", "other"})
            card = client.get("/api/games/guns-of-eschaton").json()
            self.assertEqual(card["title"], "Guns of Eschaton")
            self.assertEqual(card["source_url"], "https://example.test/new-source-slug")
            self.assertEqual(card["critic_summary"], "Saved summary")
            self.assertEqual(card["letsplay"]["url"], "https://example.test/letsplay")
            self.assertEqual(card["letsplay"]["summary"], "Saved letsplay summary")
            self.assertNotIn("source_id", card)
            self.assertEqual(client.get("/api/games/other").json()["related"], [
                {"slug": "guns-of-eschaton", "title": "Guns of Eschaton"},
            ])
            self.assertEqual(self.runs.status().run.processed, 2)
            with database.connect() as connection:
                gun_rows = connection.execute(
                    "SELECT slug FROM games WHERE source_id = '1300745108'",
                ).fetchall()
                self.assertEqual([row["slug"] for row in gun_rows], ["guns-of-eschaton"])
                history = connection.execute(
                    """SELECT slug, state FROM discovered_games
                       WHERE canonical_slug = 'guns-of-eschaton' ORDER BY id"""
                ).fetchall()
                self.assertEqual([tuple(row) for row in history], [
                    ("older-listing-slug", "done"),
                    ("older-listing-slug", "done"),
                    ("new-source-slug", "done"),
                    ("guns-title", "duplicate"),
                ])
                pending = connection.execute(
                    """SELECT slug, generation, status FROM enrichments
                       WHERE kind = 'user_reviews' AND slug = 'guns-of-eschaton'""",
                ).fetchone()
                self.assertEqual(tuple(pending), ("guns-of-eschaton", 1, "pending"))
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    async def test_different_source_id_with_reused_slug_preserves_existing_card(self):
        self.games.cards["alpha"] = {"source_id": "100", "title": "Original"}
        self.runs.request()
        await self.collect()

        self.clock.now += 60
        self.games.cards["alpha"] = {"source_id": "101", "title": "Replacement"}
        self.runs.request()
        await self.collect()
        self.assertEqual(self.client.get("/api/games/alpha").json()["title"], "Original")
        self.assertEqual(self.client.get("/api/games/alpha-2").json()["title"], "Replacement")
        with self.database.connect(write=True) as connection:
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute("UPDATE games SET source_id = '100' WHERE slug = 'alpha-2'")

    async def test_restart_expired_lease_keeps_cursor_and_fences_old_result(self):
        self.games.pages = {0: ["alpha", "beta"]}
        request = self.runs.request().run
        await self.processing.collect_once()
        await self.processing.collect_once()
        parked = self.work.claim_collection("dead", 30)
        self.assertIsInstance(parked, CollectionWork)
        self.assertEqual(parked.slug, "beta")
        self.assertIsNone(self.work.claim_collection("other", 30))
        self.assertEqual(self.runs.status().run.processed, 1)

        self.clock.now += 31
        self.database.initialize()
        self.work = SQLiteWork(self.database, self.clock)
        self.processing = self.make_processing()
        await self.collect()
        late = SourceGame.from_source(await self.games.fetch_game("beta") | {"title": "Old write"})
        self.work.record_game("dead", parked, late)
        self.assertEqual(self.runs.status().run.id, request.id)
        self.assertEqual(self.runs.status().run.processed, 2)
        self.assertEqual(self.games.discovered, [0, 1])
        self.assertEqual(self.client.get("/api/games/beta").json()["title"], "Beta")

    async def test_partial_refresh_preserves_scores_and_audience_summary(self):
        self.runs.request()
        await self.collect()
        await self.processing.enrich_once("critic_reviews")
        await self.processing.enrich_once("user_reviews")
        await self.processing.enrich_once("letsplay")

        self.clock.now += 60
        self.games.cards["alpha"] = {
            "platforms": [
                {"name": "pc", "metascore": 70, "metascore_error": True, "user_score": None},
                {"name": "Switch", "metascore": 88, "metascore_error": True, "user_score": None},
            ],
            "critic_reviews": [],
            "user_reviews": [],
        }
        self.enrichment.video_error = True
        self.runs.request()
        await self.collect()
        await self.processing.enrich_once("letsplay")
        card = self.client.get("/api/games/alpha").json()
        self.assertEqual(card["platforms"], [
            {
                "name": "pc", "metascore": 90, "user_score": None,
                "metascore_error": True, "user_score_error": False,
            },
            {
                "name": "Switch", "metascore": 88, "user_score": None,
                "metascore_error": True, "user_score_error": False,
            },
        ])
        self.assertEqual(card["critic_summary"], "Summary critic")
        self.assertIsNone(card["user_summary"])
        self.assertEqual(card["critic_review_status"], "error")
        self.assertEqual(card["user_review_status"], "unavailable")
        self.assertEqual(card["review_status"], "error")
        self.assertEqual(card["letsplay"]["status"], "error")
        self.assertEqual(card["letsplay"]["summary"], "Video summary")
        self.assertEqual(self.enrichment.review_calls, [["critic"], ["user"]])

    async def test_partial_score_failures_keep_available_reviews_and_independent_scores(self):
        self.games.cards["alpha"] = {
            "platforms": [
                {"name": "PC", "metascore": 90, "user_score": 8.5},
                {"name": "Switch", "metascore": 80, "user_score": 7.5},
                {"name": "Linux", "metascore": None, "user_score": None},
            ],
        }
        self.runs.request()
        await self.collect()

        self.clock.now += 60
        self.games.cards["alpha"] = {
            "platforms": [
                {"name": "PC", "metascore": 72, "metascore_error": True, "user_score": None},
                {"name": "Switch", "metascore": 0, "user_score": 6, "user_score_error": True},
                {"name": "Linux", "metascore": 83, "metascore_error": True, "user_score": 0},
            ],
            "critic_reviews": ["Switch critic", "Switch critic", " "],
            "user_reviews": ["PC user"],
        }
        self.runs.request()
        await self.collect()
        pending = self.client.get("/api/games/alpha").json()
        self.assertEqual(pending["critic_review_status"], "pending")
        self.assertEqual(pending["user_review_status"], "pending")
        self.assertTrue(await self.processing.enrich_once("critic_reviews"))
        self.assertTrue(await self.processing.enrich_once("user_reviews"))
        card = self.client.get("/api/games/alpha").json()
        self.assertEqual(self.enrichment.review_calls, [["Switch critic"], ["PC user"]])
        self.assertEqual(
            (card["critic_summary"], card["critic_review_status"], card["user_summary"], card["user_review_status"]),
            ("Summary Switch critic", "ready", "Summary PC user", "ready"),
        )
        self.assertEqual(card["platforms"], [
            {
                "name": "PC", "metascore": 90, "user_score": None,
                "metascore_error": True, "user_score_error": False,
            },
            {
                "name": "Switch", "metascore": 0, "user_score": 7.5,
                "metascore_error": False, "user_score_error": True,
            },
            {
                "name": "Linux", "metascore": None, "user_score": 0,
                "metascore_error": True, "user_score_error": False,
            },
        ])
        self.assertEqual(self.client.get("/api/games").json()["items"][0]["platforms"], card["platforms"])

        self.clock.now += 86400
        self.games.cards["alpha"]["platforms"] = [
            {"name": "PC", "metascore": None, "user_score": 8},
            {"name": "Switch", "metascore": 80, "user_score": None},
            {"name": "Linux", "metascore": 83, "user_score": 0},
        ]
        self.runs.request()
        await self.collect()
        recovered = self.client.get("/api/games/alpha").json()["platforms"]
        self.assertEqual(recovered, [
            {
                "name": "PC", "metascore": None, "user_score": 8,
                "metascore_error": False, "user_score_error": False,
            },
            {
                "name": "Switch", "metascore": 80, "user_score": None,
                "metascore_error": False, "user_score_error": False,
            },
            {
                "name": "Linux", "metascore": 83, "user_score": 0,
                "metascore_error": False, "user_score_error": False,
            },
        ])

    async def test_absence_and_failed_fetch_do_not_erase_the_card(self):
        self.runs.request()
        await self.collect()
        await self.processing.enrich_once("critic_reviews")
        self.clock.now += 60
        self.games.fetch_errors.add("alpha")
        self.runs.request()
        await self.collect()
        run = self.runs.status().run
        self.assertEqual(run.status, "error")
        self.assertEqual(run.processed, 0)
        self.assertEqual(run.failures, 1)
        self.assertEqual(run.error, "Game fetch failed: 1")
        self.assertEqual(run.error_code, "game_fetch_failed")
        card = self.client.get("/api/games/alpha").json()
        self.assertEqual(card["rating"], 8.8)
        self.assertEqual(card["critic_summary"], "Summary critic")
        self.assertEqual(card["critic_review_status"], "ready")

    async def test_run_replaces_failed_games_with_next_slugs_in_order(self):
        slugs = [f"game-{n:02}" for n in range(30)]
        self.games.pages = {0: slugs[:20], 1: slugs[20:]}
        self.games.fetch_errors.update((slugs[1], slugs[5]))

        self.runs.request()
        await self.processing.collect_once()
        for _ in range(2):
            await self.processing.collect_once()
        running = self.client.get("/api/status").json()["run"]
        self.assertEqual(running["status"], "running")
        self.assertEqual(running["processed"], 1)
        self.assertEqual(running["error"], "Game fetch failed: 1")
        await self.collect()

        run = self.client.get("/api/status").json()["run"]
        self.assertEqual((run["status"], run["processed"], run["target"]), ("completed", 20, 20))
        self.assertEqual(run["error"], "Game fetch failed: 2")
        self.assertEqual(self.games.fetched, slugs[:22])
        self.assertEqual(len(self.client.get("/api/games").json()["items"]), 20)
        self.runs.request()
        await self.collect()
        self.assertEqual(self.games.fetched, slugs)

    async def test_run_stops_after_five_consecutive_failures_with_untried_items_left(self):
        slugs = [f"game-{n:02}" for n in range(20)]
        self.games.pages[0] = slugs
        self.games.fetch_errors.update(slugs[:4] + slugs[5:10])
        self.runs.request()
        await self.collect()

        run = self.client.get("/api/status").json()["run"]
        self.assertEqual((run["status"], run["processed"], run["target"]), ("error", 1, 20))
        self.assertEqual(run["error"], "Game fetch failed: 9. Stopped after 5 consecutive fetch failures")
        self.assertEqual(run["failures"], 9)
        self.assertEqual(run["error_code"], "consecutive_failures")
        self.assertEqual(self.games.fetched, slugs[:10])
        self.games.fetch_errors.clear()
        self.runs.request()
        await self.collect()
        self.assertEqual(self.games.fetched, slugs)

    async def test_discovery_error_retries_same_page_in_next_run(self):
        delays = self.quicken_discovery_retries()
        self.games.discovery_errors.add(1)
        self.games.pages[1] = ["alpha", "beta"]
        self.runs.request()
        await self.collect()
        run = self.runs.status().run
        self.assertEqual(run.error, "Discovery failed on page 1")
        self.assertEqual(run.error_code, "discovery_failed")
        self.assertEqual(self.games.discovered, [0, 1, 1, 1])
        self.assertEqual(delays, [2.0, 5.0])
        self.games.discovery_errors.clear()
        self.runs.request()
        await self.collect()
        self.assertEqual(self.games.discovered, [0, 1, 1, 1, 1, 2])
        self.assertEqual(self.games.fetched, ["alpha", "beta"])

    async def test_discovery_recovers_after_temporary_failures_within_run(self):
        delays = self.quicken_discovery_retries()
        self.games.discovery_failures[1] = 2
        self.games.pages[1] = ["beta"]
        self.runs.request()
        await self.collect()
        run = self.runs.status().run
        self.assertEqual(run.status, "completed")
        self.assertEqual(run.processed, 2)
        self.assertIsNone(run.error)
        self.assertEqual(self.games.discovered, [0, 1, 1, 1, 2])
        self.assertEqual(self.games.fetched, ["alpha", "beta"])
        self.assertEqual(delays, [2.0, 5.0])

    async def test_consecutive_failure_stop_without_prior_error_keeps_message(self):
        with self.database.connect(write=True) as connection:
            connection.execute("INSERT INTO discovery_days(day) VALUES ('2026-12-09')")
            connection.execute(
                """INSERT INTO runs(day, status, processed, failures, consecutive_failures, target, error)
                   VALUES ('2026-12-09', 'running', 0, 4, 4, 20, NULL)"""
            )
            run_id = connection.execute("SELECT id FROM runs").fetchone()[0]
            _finish_run(connection, run_id, "Stopped after 5 consecutive fetch failures")
        run = self.runs.status().run
        self.assertEqual(run.status, "error")
        self.assertEqual(run.error, "Stopped after 5 consecutive fetch failures")
        self.assertEqual(run.error_code, "consecutive_failures")

    async def test_run_error_code_backfill_from_known_errors(self):
        migrations = files("metacritic_games.infrastructure.sqlite").joinpath("migrations")
        legacy_path = self.settings.db_path.with_name("errors.sqlite")
        with sqlite3.connect(legacy_path) as connection:
            for name in ("001_initial.sql", "002_consecutive_failures.sql"):
                connection.executescript(migrations.joinpath(name).read_text(encoding="utf-8"))
            connection.executescript("""
                PRAGMA user_version = 2;
                INSERT INTO discovery_days(day) VALUES ('2026-12-08');
                INSERT INTO runs(day, status, processed, failures, target, error) VALUES
                    ('2026-12-08', 'completed', 20, 2, 20, 'Game fetch failed: 2'),
                    ('2026-12-08', 'error', 0, 0, 20, 'Discovery failed on page 1'),
                    ('2026-12-08', 'error', 1, 9, 20,
                     'Game fetch failed: 9. Stopped after 5 consecutive fetch failures'),
                    ('2026-12-08', 'completed', 20, 0, 20, NULL);
            """)
        Database(legacy_path).initialize()
        with sqlite3.connect(legacy_path) as connection:
            rows = connection.execute("SELECT error, error_code FROM runs ORDER BY id").fetchall()
            self.assertEqual([tuple(row) for row in rows], [
                ("Game fetch failed: 2", "game_fetch_failed"),
                ("Discovery failed on page 1", "discovery_failed"),
                ("Game fetch failed: 9. Stopped after 5 consecutive fetch failures", "consecutive_failures"),
                (None, None),
            ])
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 5)

    async def test_catalog_rating_platform_and_related_fallback(self):
        self.games.pages = {0: ["hades2", "hades", "known", "studio", "genre", "other"]}
        self.games.cards = {
            "hades2": {
                "title": "Hades II", "developer": "Supergiant", "genres": ["Roguelike"],
                "related_slugs": ["missing", "known", "hades2", "known"],
                "platforms": [
                    {"name": "PC", "metascore": 94, "user_score": 8.7},
                    {"name": "Switch 2", "metascore": 95, "user_score": 8.5},
                ],
            },
            "hades": {"title": "Hades"},
            "studio": {"developer": "Supergiant"},
            "genre": {"genres": ["roguelike"], "platforms": [{"name": "PC", "metascore": 0}]},
            "other": {"platforms": [{"name": "PC"}]},
        }
        self.runs.request()
        await self.collect()
        result = self.client.get("/api/games", params={"q": "HADES", "platform": "switch 2"}).json()
        self.assertEqual(result["platforms"], ["PC", "Switch 2"])
        self.assertEqual(len(result["items"]), 1)
        self.assertEqual(result["items"][0]["catalog_score"], 95)
        self.assertEqual(result["items"][0]["rating"], 9.0)
        card = self.client.get("/api/games/hades2").json()
        self.assertEqual(card["catalog_score"], 94.5)
        self.assertEqual([related["slug"] for related in card["related"]], ["known", "hades", "studio", "genre"])
        self.assertIsNone(card["description"])
        items = self.client.get("/api/games?platform=PC&sort=rating").json()["items"]
        self.assertEqual([item["slug"] for item in items[-2:]], ["genre", "other"])
        self.assertEqual(items[-2]["catalog_score"], 0)
        self.assertIsNone(items[-1]["catalog_score"])
        title_items = self.client.get("/api/games?sort=title").json()["items"]
        self.assertEqual([item["title"] for item in title_items], sorted(item["title"] for item in title_items))

    async def test_catalog_list_returns_compact_cards_with_limit_and_updated_sort(self):
        self.games.pages = {0: ["alpha", "beta", "gamma"]}
        self.games.cards = {
            "alpha": {"title": "Alpha", "description": "Full text"},
            "beta": {"title": "Beta"},
            "gamma": {"title": "Gamma", "platforms": [{"name": "Xbox Series X"}]},
        }
        original_fetch = self.games.fetch_game

        async def fetch_and_advance(slug: str):
            self.clock.now += 1
            return await original_fetch(slug)

        self.games.fetch_game = fetch_and_advance
        self.runs.request()
        await self.collect()

        items = self.client.get("/api/games").json()["items"]
        self.assertEqual(len(items), 3)
        self.assertEqual(set(items[0]), {
            "slug", "title", "developer", "cover_url", "platforms",
            "rating", "catalog_score", "updated_at",
        })
        detail = self.client.get("/api/games/alpha").json()
        self.assertEqual(detail["description"], "Full text")
        self.assertIn("related", detail)

        ordered = self.client.get("/api/games", params={"sort": "updated"}).json()["items"]
        self.assertEqual([item["slug"] for item in ordered], ["gamma", "beta", "alpha"])
        limited = self.client.get("/api/games", params={"sort": "updated", "limit": 2}).json()["items"]
        self.assertEqual([item["slug"] for item in limited], ["gamma", "beta"])
        self.assertEqual(self.client.get("/api/games", params={"limit": 0}).status_code, 422)
        self.assertEqual(self.client.get("/api/games", params={"limit": 101}).status_code, 422)
        filtered = self.client.get(
            "/api/games", params={"platform": "xbox series x", "sort": "updated", "limit": 10}
        ).json()["items"]
        self.assertEqual([item["slug"] for item in filtered], ["gamma"])

    async def test_revisit_requeues_letsplay_verification(self):
        self.runs.request()
        await self.collect()
        self.assertTrue(await self.processing.enrich_once("letsplay"))
        card = self.client.get("/api/games/alpha").json()
        self.assertEqual(card["letsplay"]["status"], "ready")

        self.clock.now += 86400
        self.runs.request()
        await self.collect()
        pending = self.client.get("/api/games/alpha").json()
        self.assertEqual(pending["letsplay"]["status"], "pending")
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT generation, status FROM enrichments WHERE slug = 'alpha' AND kind = 'letsplay'"
            ).fetchone()
            self.assertEqual(tuple(row), (2, "pending"))

    async def test_video_processing_does_not_block_second_run(self):
        self.games.pages = {0: [f"game-{n:02}" for n in range(21)]}
        first = self.runs.request().run
        self.enrichment.video_gate = asyncio.Event()
        worker = asyncio.create_task(run_worker(self.processing, 0.01))

        async def wait_for_completion(run_id):
            run = None
            try:
                async with asyncio.timeout(15):
                    while True:
                        if worker.done():
                            worker.result()
                            self.fail(f"Worker exited before run {run_id} finished")
                        run = (await asyncio.to_thread(self.runs.status)).run
                        self.assertIsNotNone(run)
                        self.assertEqual(run.id, run_id)
                        if run.status in ("completed", "error"):
                            self.assertEqual(run.status, "completed", f"Run {run_id}: {run.error}")
                            return run
                        await asyncio.sleep(0.01)
            except TimeoutError:
                self.fail(f"Run {run_id} did not finish in time, last status: {run}")

        try:
            async with asyncio.timeout(15):
                await self.enrichment.video_started.wait()
            self.assertEqual((await wait_for_completion(first.id)).processed, 20)
            snapshot = await asyncio.to_thread(self.runs.status)
            status = {item.name: item for item in snapshot.workers}
            self.assertEqual(status["letsplay"].status, "running")
            self.assertEqual(status["letsplay"].game, "game-00")

            second = (await asyncio.to_thread(self.runs.request)).run
            self.assertEqual(second.id, first.id + 1)
            self.assertEqual((await wait_for_completion(second.id)).processed, 1)
            saved = await asyncio.to_thread(self.client.get, "/api/games/game-20")
            self.assertEqual(saved.status_code, 200)
            pending = await asyncio.to_thread(self.client.get, "/api/games/game-00")
            self.assertEqual(pending.json()["letsplay"]["status"], "pending")
        finally:
            worker.cancel()
            _, pending_workers = await asyncio.wait({worker}, timeout=5)
            self.assertFalse(pending_workers, "Worker did not stop in time")
            if not worker.cancelled():
                worker.result()

    async def test_worker_cancellation_propagates_during_heartbeat_cleanup(self):
        worker_started = asyncio.Event()
        heartbeat_stopping = asyncio.Event()

        async def heartbeat(name, token):
            worker_started.set()
            try:
                await asyncio.Future()
            finally:
                heartbeat_stopping.set()
                await asyncio.Future()

        async def step():
            async with self.processing._leased("catalog", "test-token"):
                await worker_started.wait()

        with patch.object(self.processing, "_renew", heartbeat):
            worker = asyncio.create_task(step())
            try:
                async with asyncio.timeout(5):
                    await heartbeat_stopping.wait()
                    worker.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await worker
            finally:
                if not worker.done():
                    worker.cancel()
                    await asyncio.gather(worker, return_exceptions=True)

    async def test_late_enrichment_cannot_overwrite_new_generation(self):
        self.runs.request()
        await self.collect()
        old = self.work.claim_enrichment("critic_reviews", "old", 90)
        self.assertIsNotNone(old)
        self.clock.now += 60
        self.games.cards["alpha"] = {"critic_reviews": ["new"], "title": "Updated"}
        self.runs.request()
        await self.collect()
        self.work.record_enrichment("old", old, "ready", "Late summary")
        self.work.release_lease("critic_reviews", "old")
        pending = self.client.get("/api/games/alpha").json()
        self.assertEqual(pending["critic_review_status"], "pending")
        self.assertIsNone(pending["critic_summary"])
        await self.processing.enrich_once("critic_reviews")
        self.assertEqual(self.client.get("/api/games/alpha").json()["critic_summary"], "Summary new")

    async def test_hourly_slot_persists_and_coalesces_with_active_run(self):
        schedule = Schedule(3600)
        self.processing = self.make_processing(schedule)
        runs = Runs(self.run_store, schedule, self.clock)
        self.processing.tick_schedule()
        self.assertIsNone(runs.status().run)
        self.assertEqual(runs.status().next_run_at, self.clock.now + 60)
        manual = runs.request().run
        self.clock.now += 60
        self.processing.tick_schedule()
        self.assertEqual(runs.status().run.id, manual.id)
        self.assertEqual(runs.status().next_run_at, self.clock.now + 3600)
        await self.collect()
        self.clock.now += 3 * 3600
        self.processing = self.make_processing(schedule)
        self.processing.tick_schedule()
        self.processing.tick_schedule()
        self.assertEqual(runs.status().run.id, manual.id + 1)
        self.assertEqual(runs.status().next_run_at, self.clock.now + 3600)
        self.assertIsInstance(self.work.claim_collection("scheduler", 30), DiscoveryWork)

    async def test_migrations_are_idempotent_and_schema_is_healthy(self):
        fresh = Database(self.settings.db_path.with_name("concurrent.sqlite"))
        with ThreadPoolExecutor(max_workers=8) as threads:
            list(threads.map(lambda _: fresh.initialize(), range(8)))
        fresh.initialize()
        with sqlite3.connect(fresh.path) as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 5)
            self.assertEqual(connection.execute("PRAGMA journal_mode").fetchone()[0], "wal")
