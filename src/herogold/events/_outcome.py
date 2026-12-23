"""What ``publish`` returns: ``Published`` or ``PublishFailed``, which can wait for the async consumers."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Collection
from concurrent.futures import wait
from time import monotonic
from typing import TYPE_CHECKING, Any

from ._run import Run, running_loop

if TYPE_CHECKING:
    from collections.abc import Generator

type Result = Run | Exception | None
"""What one consumer came to: an async call, a failure, or ``None``."""

_CHECK_LOOP_SECONDS = 1


class _Outcome(Awaitable["Published | PublishFailed"]):
    """What ``publish`` returns. Await it, or call ``wait`` in a thread, to include the async consumers."""

    _results: Collection[Result]

    def __await__(self) -> Generator[Any, None, Published | PublishFailed]:
        return self._settle().__await__()

    def wait(self, timeout: float | None = None) -> Published | PublishFailed:
        """Block this thread until the async consumers of this one event are done. In async code, await instead.

        Raises:
            RuntimeError: If an event loop runs in this thread, because this would block it.
            TimeoutError: If they aren't done after ``timeout`` seconds. They keep running.

        """
        if running_loop() is not None:
            msg = "wait() would block the event loop of this thread, so await the outcome instead"
            raise RuntimeError(msg)
        deadline = None if timeout is None else monotonic() + timeout
        while busy := [run for run in self._runs() if not run.done.done()]:
            remaining = _CHECK_LOOP_SECONDS if deadline is None else min(_CHECK_LOOP_SECONDS, deadline - monotonic())
            if remaining <= 0:
                msg = f"{len(busy)} async consumers aren't done after {timeout} seconds"
                raise TimeoutError(msg)
            wait([run.done for run in busy], timeout=remaining)
            for run in busy:
                run.give_up_if_loop_closed()
        return self._settled()

    async def _settle(self) -> Published | PublishFailed:
        if runs := self._runs():
            # Unlike gather, wait leaves the consumers running if the publisher is cancelled.
            await asyncio.wait([asyncio.wrap_future(run.done) for run in runs])
        return self._settled()

    def _runs(self) -> list[Run]:
        return [result for result in self._results if isinstance(result, Run)]

    def _settled(self) -> Published | PublishFailed:
        return outcome_of([result.done.result() if isinstance(result, Run) else result for result in self._results])


class Published(list[None], _Outcome):
    """No consumer has failed so far. Holds one ``None`` per consumer."""


class PublishFailed(ExceptionGroup[Exception], _Outcome):
    """The failures so far."""


def outcome_of(results: Collection[Result]) -> Published | PublishFailed:
    """Give the failures in ``results``. An async call that is still in there counts as not failed."""
    failures = [
        result
        for result in results
        if isinstance(result, Exception)
    ]
    outcome = PublishFailed("consumers failed", failures) if failures else Published([None] * len(results))
    outcome._results = results  # noqa: SLF001 # Private to this module.
    return outcome
