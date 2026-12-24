"""One call of an async consumer, which its loop runs and any thread can wait for."""

from __future__ import annotations

import asyncio
from concurrent.futures import Future, InvalidStateError
from contextlib import suppress
from typing import TYPE_CHECKING, cast

from ._data import ConsumerCancelled

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine

    from herogold.events import EventData

    from ._consumers import Listener
    from ._data import Consumer


class Run:
    """One call of an async consumer."""

    def __init__(
        self,
        listener: Listener,
        call: Coroutine[EventData, EventData, None],
        loop: asyncio.AbstractEventLoop,
        on_end: Callable[[Run, Exception | None], None],
    ) -> None:
        """Prepare ``call``, and call ``on_end`` with its failure, or ``None``, just before ``done`` is set."""
        self.consumer: Consumer[EventData] = listener.consumer
        self.loop = loop
        self.task: asyncio.Task[None] | None = None
        self.cancelled = False
        self.done: Future[Exception | None] = Future()
        """Holds the failure, or ``None``. It isn't an asyncio future, because threads wait for it too."""
        self._turns = listener.turns
        self._call = call
        self._on_end = on_end

    def start(self) -> None:
        """Start the call. Only call this in the thread of ``loop``."""
        if self.cancelled:
            self._end()
            return
        self.task = self.loop.create_task(self._turns.run(self._call) if self._turns else self._call)
        self.task.add_done_callback(self._finish)

    def cancel(self) -> None:
        """Cancel the call, also if it hasn't started. Only call this in the thread of ``loop``."""
        match self.task:
            case None:
                self.cancelled = True
            case task:
                task.cancel()

    def give_up_if_loop_closed(self) -> None:
        """End a call whose loop was closed before it could finish, so nothing waits for it forever."""
        if self.loop.is_closed() and not self.done.done():
            self.cancelled = True
            with suppress(InvalidStateError):  # Another thread was first.
                self._end()

    def _finish(self, task: asyncio.Task[None]) -> None:
        self.cancelled = task.cancelled()
        self._end(None if self.cancelled else cast("Exception | None", task.exception()))

    def _end(self, error: Exception | None = None) -> None:
        if self.cancelled:
            error = ConsumerCancelled("the consumer was cancelled before it finished")
            if self.task is None or self.task.done():
                self._call.close()  # It may never have started.
        self._on_end(self, error)
        self.done.set_result(error)


def running_loop() -> asyncio.AbstractEventLoop | None:
    """Return the event loop that runs in this thread."""
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        return None
