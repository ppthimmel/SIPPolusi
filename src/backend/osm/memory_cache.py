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
from collections.abc import Awaitable, Callable
from typing import Any, Generic, TypeVar

logger = logging.getLogger("osm")

V = TypeVar("V")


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
        logger.info("%s %s loaded into memory in %.1f s", self.name, key, time.perf_counter() - started)

    async def wait(self) -> None:
        """Wait for the running load, if any (start-up warm-up and tests)."""
        if self._task is not None:
            await asyncio.gather(self._task, return_exceptions=True)

    async def close(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
