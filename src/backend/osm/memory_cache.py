"""One value loaded in the background and kept in memory (the city graph, a window's weights).

Readers never wait for a load: get(key) returns the value when it is the one for key and
None otherwise, and the caller then reads the database as before. request(key, load)
starts loading key unless it is already loaded or loading. A failed load is logged and
retried no sooner than retry_s later, so an unreachable database is not hit by a load on
every request.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Generic, TypeVar

from .errors import CacheUnavailable

logger = logging.getLogger("osm")

V = TypeVar("V")


def rss_mb() -> float | None:
    """Resident memory of this process in MB (Linux /proc; None elsewhere), logged after each load."""
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


class RouteFallbackLimit:
    """Caps route reads that go to the database because the route data is not in memory yet.

    Those reads are the ones that ran the pool dry in the #111 load test (a route subgraph
    read holds two connections, a weight read one). While the city graph or a window loads
    (start-up, a new instance under load, a new graph_version or window) at most `slots`
    of them run at once, so the pool keeps connections for the loads themselves, heatmaps
    and the rest. A read waits up to wait_s for a slot and then gets 503 route_busy.
    Callers re-check memory once they hold a slot: the data may have loaded meanwhile.
    """

    def __init__(self, slots: int = 3, wait_s: float = 5.0):
        self._slots = asyncio.Semaphore(slots)
        self._wait_s = wait_s

    @asynccontextmanager
    async def slot(self) -> AsyncIterator[None]:
        try:
            if self._slots.locked():
                await asyncio.wait_for(self._slots.acquire(), self._wait_s)
            else:
                # A free slot is taken without waiting (wait_for(..., 0) would refuse it).
                await self._slots.acquire()
        except (TimeoutError, asyncio.TimeoutError):
            raise CacheUnavailable("Data rute sedang dimuat ke memori dan jalur basis data sedang penuh; "
                                   "coba lagi sebentar lagi.", CacheUnavailable.ROUTE_BUSY) from None
        try:
            yield
        finally:
            self._slots.release()


class BackgroundValue(Generic[V]):
    def __init__(self, name: str, retry_s: float = 60.0, clock: Callable[[], float] = time.monotonic):
        self.name = name
        self._retry_s = retry_s
        self._clock = clock
        self._key: Any = None
        self._value: V | None = None
        self._task: asyncio.Task | None = None
        self._failed: tuple[Any, float] | None = None

    @property
    def key(self) -> Any:
        return self._key

    def get(self, key: Any) -> V | None:
        return self._value if self._value is not None and self._key == key else None

    @property
    def loading(self) -> bool:
        return self._task is not None and not self._task.done()

    def request(self, key: Any, load: Callable[[], Awaitable[V]]) -> None:
        """Start loading key in the background, unless it is loaded, a load is running, or
        loading key failed less than retry_s ago. A different key requested during a load
        is loaded by a later request, after this load ends."""
        if self.get(key) is not None or self.loading:
            return
        if self._failed is not None and self._failed[0] == key and self._clock() - self._failed[1] < self._retry_s:
            return
        self._task = asyncio.create_task(self._load(key, load), name=f"load {self.name} {key}")

    async def _load(self, key: Any, load: Callable[[], Awaitable[V]]) -> None:
        started = time.perf_counter()
        try:
            value = await load()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # logged and retried later: requests keep reading the database
            self._failed = (key, self._clock())
            logger.warning("%s %s not loaded into memory (%s: %s); requests read the database",
                           self.name, key, type(exc).__name__, exc)
            return
        self._key, self._value, self._failed = key, value, None
        rss = rss_mb()
        logger.info("%s %s loaded into memory in %.1f s%s", self.name, key, time.perf_counter() - started,
                    f" (process RSS {rss:.0f} MB)" if rss is not None else "")

    async def wait(self) -> None:
        """Wait for the running load, if any (start-up warm-up and tests)."""
        if self._task is not None:
            await asyncio.gather(self._task, return_exceptions=True)

    async def close(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
