from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo

from .games import ENRICHMENTS, EnrichmentKind

BATCH_SIZE = 20
MAX_CONSECUTIVE_FAILURES = 5
LOCAL_TIMEZONE = ZoneInfo("Asia/Yekaterinburg")
WORKERS = ("catalog", *ENRICHMENTS)

RunStatus = Literal["queued", "running", "completed", "error"]
RunErrorCode = Literal["game_fetch_failed", "discovery_failed", "consecutive_failures"]


def local_day(now: float) -> str:
    return datetime.fromtimestamp(now, LOCAL_TIMEZONE).date().isoformat()


@dataclass(frozen=True)
class Run:
    id: int
    status: RunStatus
    processed: int
    target: int
    failures: int
    error: str | None
    error_code: RunErrorCode | None


@dataclass(frozen=True)
class WorkerStatus:
    name: str
    status: Literal["idle", "running"]
    game: str | None


@dataclass(frozen=True)
class Status:
    run: Run | None
    workers: tuple[WorkerStatus, ...]
    next_run_at: float | None


@dataclass(frozen=True)
class Schedule:
    interval: int

    def next_after(self, now: float) -> int:
        return (int(now) // self.interval + 1) * self.interval


@dataclass(frozen=True)
class DiscoveryWork:
    run_id: int
    day: str
    page: int


@dataclass(frozen=True)
class CollectionWork:
    run_id: int
    item_id: int
    slug: str


@dataclass(frozen=True)
class EnrichmentWork:
    slug: str
    kind: EnrichmentKind
    generation: int
    payload: list[str] | str
