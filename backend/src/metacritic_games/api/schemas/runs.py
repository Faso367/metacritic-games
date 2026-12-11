from dataclasses import dataclass
from datetime import UTC, datetime

from metacritic_games.domain.runs import Run, Status, WorkerStatus


@dataclass(frozen=True)
class StatusResponse:
    run: Run | None
    workers: tuple[WorkerStatus, ...]
    next_run_at: datetime | None

    @classmethod
    def from_status(cls, status: Status) -> "StatusResponse":
        next_at = status.next_run_at
        return cls(
            status.run, status.workers,
            datetime.fromtimestamp(next_at, UTC) if next_at is not None else None,
        )
