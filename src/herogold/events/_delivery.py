"""How consumers are called, awaited and cancelled."""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from logging import getLogger
from typing import TYPE_CHECKING, Any

from herogold.errors import _return_exception

from ._outcome import outcome_of, task_result

if TYPE_CHECKING:
    from collections.abc import Callable

    from ._consumers import Listener
    from ._data import Consumer, EventData
    from ._outcome import Published, PublishFailed, Result

logger = getLogger("herogold.events")


class Delivery:
    """Calls consumers, and keeps track of the async ones that are running."""

    def __init__(self, on_failure: Callable[[EventData, Consumer[Any], Exception], None]) -> None:
        """Call ``on_failure`` with the event, the consumer and the error each time a consumer fails."""
        self._on_failure = on_failure
        self._running: dict[asyncio.Task[None], Consumer[Any]] = {}

    def deliver(self, data: EventData, listeners: list[Listener]) -> Published | PublishFailed:
        """Call the sync consumers in order, then start the async ones."""
        # Calling an async consumer only makes its coroutine, so every sync consumer is done before any task starts.
        returned = [(listener, _return_exception(listener.consumer, data)) for listener in listeners]
        results = [
            self._start_task(value, listener, data) if isinstance(value, Coroutine) else value for listener, value in returned
        ]
        for listener, result in zip(listeners, results, strict=True):
            if isinstance(result, Exception):
                self._on_failure(data, listener.consumer, result)
        return outcome_of(results)

    async def join(self, timeout: float | None) -> list[Consumer[Any]]:  # noqa: ASYNC109 # It cancels the consumers.
        """Wait for the running consumers. Cancel those still running after ``timeout`` seconds, and return them."""
        if asyncio.current_task() in self._running:
            msg = "a consumer can't join its own bus, because it would wait for itself"
            raise RuntimeError(msg)
        loop = asyncio.get_running_loop()
        deadline = None if timeout is None else loop.time() + timeout
        cancelled: list[Consumer[Any]] = []
        while running := {task: consumer for task, consumer in self._running.items() if task.get_loop() is loop}:
            remaining = None if deadline is None else max(0, deadline - loop.time())
            _, late = await asyncio.wait(running, timeout=remaining)
            await _cancel(late)
            # A consumer can ignore the cancellation and finish anyway.
            cancelled += [consumer for task, consumer in running.items() if task in late and task.cancelled()]
        if cancelled:
            names = ", ".join(dict.fromkeys(map(_name_of, cancelled)))
            loop.call_exception_handler({"message": f"join timed out and cancelled {names}"})
        return cancelled

    def _start_task(self, coroutine: Coroutine[Any, Any, None], listener: Listener, data: EventData) -> Result:
        consumer = listener.consumer
        loop = _running_loop()
        if loop is None:
            coroutine.close()
            return RuntimeError(f"{_name_of(consumer)} is async, so it needs a running event loop")

        def finish(task: asyncio.Task[None]) -> None:
            coroutine.close()  # For one that was cancelled before its turn. Otherwise this does nothing.
            del self._running[task]
            if not task.cancelled() and (error := task_result(task)):
                self._on_failure(data, consumer, error)

        task = loop.create_task(listener.turns.run(coroutine) if listener.turns else coroutine)
        self._running[task] = consumer  # The loop itself only keeps a weak reference to a task.
        task.add_done_callback(finish)
        return task


def report_unhandled(consumer: Consumer[Any], error: Exception) -> None:
    """Report a failure nobody subscribed to. The loop's handler prints by default, and an app can replace it."""
    message = f"unhandled failure in consumer {_name_of(consumer)}"
    loop = _running_loop()
    if loop is None:
        logger.error(message, exc_info=error)
    else:
        loop.call_exception_handler({"message": message, "exception": error})


async def _cancel(tasks: set[asyncio.Task[None]]) -> None:
    """Cancel ``tasks`` and wait until they stop."""
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.wait(tasks)


def _running_loop() -> asyncio.AbstractEventLoop | None:
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        return None


def _name_of(consumer: Consumer[Any]) -> str:
    return getattr(consumer, "__qualname__", repr(consumer))
