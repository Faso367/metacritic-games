import asyncio
import logging
import signal
from collections.abc import Awaitable, Callable
from functools import partial
from sqlite3 import OperationalError

from .application.processing import Processing
from .bootstrap import Settings, build_worker
from .domain.games import ENRICHMENTS

logger = logging.getLogger(__name__)


async def _poll(operation: Callable[[], Awaitable[bool]], seconds: float) -> None:
    while True:
        try:
            if await operation():
                continue
        except OperationalError:
            logger.warning("SQLite operation failed, retrying")
        await asyncio.sleep(seconds)


async def run_worker(processing: Processing, poll_seconds: float) -> None:
    async def schedule() -> bool:
        await asyncio.to_thread(processing.tick_schedule)
        return False

    async with asyncio.TaskGroup() as tasks:
        if processing.schedule is not None:
            tasks.create_task(_poll(schedule, poll_seconds))
        tasks.create_task(_poll(processing.collect_once, poll_seconds))
        for kind in ENRICHMENTS:
            tasks.create_task(_poll(partial(processing.enrich_once, kind), poll_seconds))


async def _serve(settings: Settings) -> None:
    processing = build_worker(settings)
    task = asyncio.create_task(run_worker(processing, settings.poll_seconds))
    loop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGTERM, task.cancel)
    try:
        await task
    except asyncio.CancelledError:
        pass
    finally:
        loop.remove_signal_handler(signal.SIGTERM)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    # HTTP client request logs can include signed caption URLs.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(_serve(Settings.from_env()))


if __name__ == "__main__":
    main()
