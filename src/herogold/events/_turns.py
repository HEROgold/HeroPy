"""How an async consumer with a ``limit`` waits for its turn."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING
from weakref import WeakKeyDictionary

if TYPE_CHECKING:
    from collections.abc import Coroutine

    from herogold.events import EventData


class Turns:
    """Lets at most ``limit`` calls of one async consumer run at once. The others wait, in order."""

    def __init__(self, limit: int) -> None:
        """Allow ``limit`` calls at once.

        Raises:
            ValueError: If ``limit`` is less than 1, because that would never let a consumer run.

        """
        check_limit(limit)
        self._limit = limit
        # A semaphore only works on one loop, and an app or its tests can call asyncio.run more than once.
        self._semaphores: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = WeakKeyDictionary()

    async def run(self, call: Coroutine[EventData, EventData, None]) -> None:
        """Wait for a turn, then run ``call``."""
        semaphore = self._semaphores.setdefault(
            asyncio.get_running_loop(),
            asyncio.Semaphore(self._limit),
        )
        async with semaphore:
            await call


def check_limit(limit: int | None) -> None:
    """Raise ``ValueError`` for a limit that would never let a consumer run."""
    if limit is not None and limit < 1:
        msg = f"limit must be at least 1, not {limit}"
        raise ValueError(msg)
