from collections.abc import Callable
from time import time

from metacritic_games.domain.runs import Schedule, Status, local_day

from .ports import RunStore


class Runs:
    def __init__(
        self, store: RunStore, schedule: Schedule | None, clock: Callable[[], float] = time,
    ) -> None:
        self.store = store
        self.schedule = schedule
        self.clock = clock

    def request(self) -> Status:
        now = self.clock()
        return self.store.request_run(now, local_day(now), self.schedule)

    def status(self) -> Status:
        return self.store.status(self.clock(), self.schedule)
