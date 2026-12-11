import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from itertools import chain
from contextlib import asynccontextmanager
from time import time
from uuid import uuid4

from metacritic_games.domain.games import EnrichmentKind, SourceGame, normalize_slug, optional_text
from metacritic_games.domain.runs import DiscoveryWork, Schedule, local_day

from .ports import EnrichmentSource, GameSource, Scheduler, WorkerStore

logger = logging.getLogger(__name__)


class Processing:
    def __init__(
        self,
        store: WorkerStore,
        scheduler: Scheduler,
        games: GameSource,
        enrichment: EnrichmentSource,
        schedule: Schedule | None,
        lease_seconds: float,
        clock: Callable[[], float] = time,
        discovery_backoff: tuple[float, ...] = (2.0, 5.0),
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.store = store
        self.scheduler = scheduler
        self.games = games
        self.enrichment = enrichment
        self.schedule = schedule
        self.lease_seconds = lease_seconds
        self.clock = clock
        self.discovery_backoff = discovery_backoff
        self.sleep = sleep

    def tick_schedule(self) -> None:
        if self.schedule is not None:
            now = self.clock()
            self.scheduler.schedule_run(now, local_day(now), self.schedule)

    async def _renew(self, name: str, token: str) -> None:
        try:
            while True:
                await asyncio.sleep(self.lease_seconds / 3)
                if not await asyncio.to_thread(self.store.renew_lease, name, token, self.lease_seconds):
                    logger.warning("Worker lease expired: %s", name)
                    return
        except Exception as error:
            logger.warning("Worker heartbeat failed: %s (%s)", name, type(error).__name__)

    @asynccontextmanager
    async def _leased(self, name: str, token: str) -> AsyncIterator[None]:
        heartbeat = asyncio.create_task(self._renew(name, token))
        try:
            yield
        finally:
            heartbeat.cancel()
            try:
                await asyncio.gather(heartbeat, return_exceptions=True)
            finally:
                await asyncio.to_thread(self.store.release_lease, name, token)

    async def collect_once(self) -> bool:
        token = uuid4().hex
        work = await asyncio.to_thread(self.store.claim_collection, token, self.lease_seconds)
        if work is None:
            return False
        async with self._leased("catalog", token):
            if isinstance(work, DiscoveryWork):
                try:
                    slugs = await self._discover(work)
                except Exception as error:
                    logger.warning("Discovery failed on page %d (%s)", work.page, type(error).__name__)
                    await asyncio.to_thread(self.store.fail_discovery, token, work)
                else:
                    await asyncio.to_thread(self.store.record_discovery, token, work, slugs)
                return True
            try:
                game = SourceGame.from_source(await self.games.fetch_game(work.slug))
            except Exception as error:
                logger.warning("Game fetch failed: %s (%s)", work.slug, type(error).__name__)
                await asyncio.to_thread(self.store.fail_game, token, work)
            else:
                await asyncio.to_thread(self.store.record_game, token, work, game)
            return True

    async def _discover(self, work: DiscoveryWork) -> list[str]:
        attempts = len(self.discovery_backoff) + 1
        error: Exception | None = None
        for attempt, delay in enumerate(chain((0.0,), self.discovery_backoff)):
            if delay:
                await self.sleep(delay)
            try:
                discovered = await self.games.discover(work.page)
                if not isinstance(discovered, list):
                    raise ValueError("Expected a list of discovered game slugs")
                return list(dict.fromkeys(normalize_slug(slug) for slug in discovered))
            except Exception as exc:
                error = exc
                logger.warning(
                    "Discovery page %d attempt %d/%d failed (%s)",
                    work.page, attempt + 1, attempts, type(exc).__name__,
                )
        assert error is not None
        raise error

    async def enrich_once(self, kind: EnrichmentKind) -> bool:
        token = uuid4().hex
        work = await asyncio.to_thread(self.store.claim_enrichment, kind, token, self.lease_seconds)
        if work is None:
            return False
        async with self._leased(kind, token):
            try:
                if isinstance(work.payload, str):
                    raw = await self.enrichment.letsplay(work.payload)
                    result = None if raw is None else {
                        field: optional_text(raw.get(field)) for field in ("url", "title", "summary")
                    }
                    if result is not None and not result["url"]:
                        raise ValueError("Letsplay must have a URL")
                else:
                    result = optional_text(await self.enrichment.summarize(work.payload))
            except Exception as error:
                logger.warning("%s failed for %s (%s)", kind, work.slug, type(error).__name__)
                await asyncio.to_thread(self.store.record_enrichment, token, work, "error", None)
            else:
                status = "unavailable" if result is None else "ready"
                await asyncio.to_thread(self.store.record_enrichment, token, work, status, result)
            return True
