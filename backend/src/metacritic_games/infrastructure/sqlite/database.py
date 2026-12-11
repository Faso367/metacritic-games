import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from importlib.resources import files
from pathlib import Path
from time import monotonic, sleep

BUSY_TIMEOUT_SECONDS = 5


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def connect(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(
            self.path, isolation_level=None, timeout=BUSY_TIMEOUT_SECONDS,
        )
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        migrations = sorted(
            (int(resource.name.split("_", 1)[0]), resource)
            for resource in files(__package__).joinpath("migrations").iterdir()
            if resource.is_file() and resource.name.endswith(".sql")
        )
        if not migrations:
            raise RuntimeError("SQLite migrations are missing")
        versions = [version for version, _ in migrations]
        if versions != list(range(1, len(versions) + 1)):
            raise RuntimeError("SQLite migrations must have consecutive versions")

        self._enable_wal()
        with self.connect(write=True) as connection:
            current = connection.execute("PRAGMA user_version").fetchone()[0]
            if current > versions[-1]:
                raise RuntimeError("SQLite database requires a newer backend")
            for version, source in migrations[current:]:
                statement = ""
                for line in source.read_text(encoding="utf-8").splitlines(keepends=True):
                    statement += line
                    if sqlite3.complete_statement(statement):
                        connection.execute(statement)
                        statement = ""
                if statement.strip():
                    raise RuntimeError(f"Incomplete SQLite migration {source.name}")
                connection.execute(f"PRAGMA user_version = {version}")

    def _enable_wal(self) -> None:
        connection = sqlite3.connect(
            self.path, isolation_level=None, timeout=BUSY_TIMEOUT_SECONDS,
        )
        deadline = monotonic() + BUSY_TIMEOUT_SECONDS
        try:
            while True:
                try:
                    mode = connection.execute("PRAGMA journal_mode = WAL").fetchone()[0]
                except sqlite3.OperationalError as error:
                    # The first switch to WAL can report BUSY without waiting for SQLite's timeout.
                    if error.sqlite_errorcode not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                        raise
                    if monotonic() >= deadline:
                        raise
                    sleep(0.05)
                else:
                    if mode != "wal":
                        raise RuntimeError("SQLite database requires WAL journal mode")
                    return
        finally:
            connection.close()
