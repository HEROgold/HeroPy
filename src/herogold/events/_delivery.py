"""How consumers are called, awaited and cancelled."""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine, Iterable
from contextlib import suppress
from typing import TYPE_CHECKING

from herogold.errors import _return_exception
from herogold.log import getLogger

from ._outcome import outcome_of
from ._run import Run, running_loop

if TYPE_CHECKING:
    from collections.abc import Callable

    from ._consumers import Listener
    from ._data import Consumer, EventData
    from ._outcome import Published, PublishFailed, Result

logger = getLogger("herogold.events")


class Delivery[Data: EventData]:
    """Calls consumers, and keeps track of the async ones that are running."""

    def __init__(self, on_failure: Callable[[EventData, Consumer[Data], Exception], None]) -> None:
        """Call ``on_failure`` with the event, the consumer and the error each time a consumer fails."""
        self._on_failure = on_failure
        self._runs: dict[Run, None] = {}  # A dict keeps the order, and other threads can change it safely.
        self._loop: asyncio.AbstractEventLoop | None = None

    def deliver(self, data: EventData, listeners: Iterable[Listener[EventData]]) -> Published | PublishFailed:
        """Call the sync consumers in order, then start the async ones."""
        self.remember_loop()
        # Calling an async consumer only makes its coroutine,
        # so every sync consumer is done before any async one starts.
        returned = [
            (listener, _return_exception(listener.consumer, data))
            for listener in listeners
        ]
        results = [
            self._start(value, listener, data) if isinstance(value, Coroutine) else value
            for listener, value in returned
        ]
        for listener, result in zip(listeners, results, strict=True):
            if isinstance(result, Exception):
                self._on_failure(data, listener.consumer, result)
        return outcome_of(results)

    async def join(self, timeout: float | None) -> list[Consumer[Data]]:  # noqa: ASYNC109 # It cancels the consumers.
        """Wait for the running consumers. Cancel those still running after ``timeout`` seconds, and return them.

        Raises:
            RuntimeError: If a consumer of this bus calls it, because it would wait for itself

        """
        self.remember_loop()
        loop = asyncio.get_running_loop()
        deadline = None if timeout is None else loop.time() + timeout
        cancelled: list[Consumer[Data]] = []

        if any(run.task is asyncio.current_task() for run in self._runs_on(loop)):
            msg = "a consumer can't join its own bus, because it would wait for itself"
            raise RuntimeError(msg)

        while runs := {asyncio.wrap_future(run.done): run for run in self._runs_on(loop)}:
            remaining = None if deadline is None else max(0, deadline - loop.time())
            _, late = await asyncio.wait(runs, timeout=remaining)
            for done in late:
                runs[done].cancel()
            if late:
                await asyncio.wait(late)
            # A consumer can ignore the cancellation and finish anyway.
            cancelled += [run.consumer for done, run in runs.items() if done in late and run.cancelled]
        if cancelled:
            names = ", ".join(dict.fromkeys(map(_name_of, cancelled)))
            loop.call_exception_handler({"message": f"join timed out and cancelled {names}"})
        return cancelled

    def remember_loop(self) -> None:
        """Remember the loop that runs in this thread, for events that other threads publish.

        A remembered loop stays until it stops, so a short-lived loop in a worker thread doesn't take its place.
        """
        loop = running_loop()
        if loop is None or (self._loop is not None and self._loop.is_running()):
            return
        self._loop = loop
        for run in list(self._runs):
            run.give_up_if_loop_closed()

    def _start(self, call: Coroutine[EventData, EventData, None], listener: Listener[Data], data: EventData) -> Result:
        """Start an async consumer on the loop of this thread, or else on the remembered one."""

        def on_end(run: Run, error: Exception | None) -> None:
            self._runs.pop(run, None)
            if error and not run.cancelled:
                self._on_failure(data, listener.consumer, error)

        here = running_loop()
        loop = here or self._loop
        if loop is not None and loop.is_running():
            run = Run(listener, call, loop, on_end)
            self._runs[run] = None
            if here:
                run.start()
                return run
            with suppress(RuntimeError):  # The loop closed just now.
                loop.call_soon_threadsafe(run.start)
                return run
            del self._runs[run]
        call.close()
        return RuntimeError(f"{_name_of(listener.consumer)} is async, so it needs a running event loop")

    def _runs_on(self, loop: asyncio.AbstractEventLoop) -> list[Run]:
        return [run for run in list(self._runs) if run.loop is loop]


def report_unhandled[Data: EventData](consumer: Consumer[Data], error: Exception) -> None:
    """Report a failure nobody subscribed to. The loop's handler prints by default, and an app can replace it."""
    message = f"unhandled failure in consumer {_name_of(consumer)}"
    match running_loop():
        case None:
            logger.error(message, exc_info=error)
        case loop:
            loop.call_exception_handler({"message": message, "exception": error})


def _name_of[Data: EventData](consumer: Consumer[Data]) -> str:
    return getattr(consumer, "__qualname__", repr(consumer))
