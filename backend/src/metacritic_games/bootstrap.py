import os
from dataclasses import dataclass
from math import isfinite
from pathlib import Path

from .application.catalog import Catalog
from .application.processing import Processing
from .application.runs import Runs
from .domain.runs import Schedule
from .infrastructure.sqlite.catalog import SQLiteCatalog
from .infrastructure.sqlite.database import Database
from .infrastructure.sqlite.runs import SQLiteRuns
from .infrastructure.sqlite.work import SQLiteWork


@dataclass(frozen=True)
class Settings:
    db_path: Path
    schedule_interval_seconds: int = 3600
    poll_seconds: float = 1
    lease_seconds: float = 60
    discovery_backoff: tuple[float, ...] = (2.0, 5.0)

    @classmethod
    def from_env(cls) -> "Settings":
        path = os.getenv("METACRITIC_DB_PATH", "data/metacritic.sqlite3")
        interval = int(os.getenv("METACRITIC_SCHEDULE_INTERVAL_SECONDS", "3600"))
        poll = float(os.getenv("METACRITIC_WORKER_POLL_SECONDS", "1"))
        lease = float(os.getenv("METACRITIC_WORKER_LEASE_SECONDS", "60"))
        backoff = cls._backoff(os.getenv("METACRITIC_DISCOVERY_BACKOFF_SECONDS", "2,5"))
        if interval < 0:
            raise ValueError("METACRITIC_SCHEDULE_INTERVAL_SECONDS must be non-negative")
        if not isfinite(poll) or poll <= 0:
            raise ValueError("METACRITIC_WORKER_POLL_SECONDS must be positive")
        if not isfinite(lease) or lease <= 0:
            raise ValueError("METACRITIC_WORKER_LEASE_SECONDS must be positive")
        return cls(Path(path).expanduser().resolve(), interval, poll, lease, backoff)

    @staticmethod
    def _backoff(raw: str) -> tuple[float, ...]:
        delays = []
        for part in raw.split(","):
            delay = float(part.strip())
            if not isfinite(delay) or delay < 0:
                raise ValueError("METACRITIC_DISCOVERY_BACKOFF_SECONDS must list non-negative numbers")
            delays.append(delay)
        return tuple(delays)

    @property
    def schedule(self) -> Schedule | None:
        return Schedule(self.schedule_interval_seconds) if self.schedule_interval_seconds else None


@dataclass(frozen=True)
class ApiServices:
    catalog: Catalog
    runs: Runs


def build_api(settings: Settings) -> ApiServices:
    database = Database(settings.db_path)
    database.initialize()
    return ApiServices(Catalog(SQLiteCatalog(database)), Runs(SQLiteRuns(database), settings.schedule))


def build_worker(settings: Settings) -> Processing:
    from .infrastructure.sources.enrichment import EnrichmentSource
    from .infrastructure.sources.metacritic import MetacriticSource

    database = Database(settings.db_path)
    database.initialize()
    return Processing(
        SQLiteWork(database), SQLiteRuns(database), MetacriticSource(), EnrichmentSource(),
        settings.schedule, settings.lease_seconds, discovery_backoff=settings.discovery_backoff,
    )
