from sqlite3 import Connection

from metacritic_games.domain.runs import BATCH_SIZE, WORKERS, Run, Schedule, Status, WorkerStatus

from .database import Database


def _request_run(connection: Connection, day: str) -> None:
    if connection.execute(
        "SELECT 1 FROM runs WHERE status IN ('queued', 'running')"
    ).fetchone() is not None:
        return
    connection.execute("INSERT OR IGNORE INTO discovery_days(day) VALUES (?)", (day,))
    connection.execute(
        "INSERT INTO runs(day, status, target) VALUES (?, 'queued', ?)", (day, BATCH_SIZE)
    )


def _status(connection: Connection, now: float, schedule: Schedule | None) -> Status:
    latest = connection.execute(
        "SELECT id, status, processed, target, error, failures, error_code FROM runs ORDER BY id DESC LIMIT 1"
    ).fetchone()
    leases = {
        row["name"]: row["game"] for row in connection.execute(
            "SELECT name, game FROM worker_leases WHERE expires_at > ?", (now,)
        )
    }
    next_at = None
    if schedule is not None:
        row = connection.execute(
            "SELECT next_at FROM scheduler WHERE interval_seconds = ?", (schedule.interval,)
        ).fetchone()
        next_at = row["next_at"] if row is not None else schedule.next_after(now)
    return Status(
        run=Run(**dict(latest)) if latest is not None else None,
        workers=tuple(
            WorkerStatus(name, "running" if name in leases else "idle", leases.get(name))
            for name in WORKERS
        ),
        next_run_at=next_at,
    )


class SQLiteRuns:
    def __init__(self, database: Database) -> None:
        self.database = database

    def request_run(self, now: float, day: str, schedule: Schedule | None) -> Status:
        with self.database.connect(write=True) as connection:
            _request_run(connection, day)
            return _status(connection, now, schedule)

    def status(self, now: float, schedule: Schedule | None) -> Status:
        with self.database.connect() as connection:
            return _status(connection, now, schedule)

    def schedule_run(self, now: float, day: str, schedule: Schedule) -> None:
        # Fast path: read the persisted slot without a write transaction.
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT interval_seconds, next_at FROM scheduler"
            ).fetchone()
        if row is not None and row["interval_seconds"] == schedule.interval and now < row["next_at"]:
            return
        with self.database.connect(write=True) as connection:
            # Re-check in the write transaction: another scheduler may have
            # advanced the slot since the probe.
            row = connection.execute("SELECT interval_seconds, next_at FROM scheduler").fetchone()
            if row is not None and row["interval_seconds"] == schedule.interval and now < row["next_at"]:
                return
            if row is not None and row["interval_seconds"] == schedule.interval:
                _request_run(connection, day)
            connection.execute(
                """INSERT INTO scheduler(id, interval_seconds, next_at) VALUES (1, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET interval_seconds = excluded.interval_seconds,
                                                 next_at = excluded.next_at""",
                (schedule.interval, schedule.next_after(now)),
            )
