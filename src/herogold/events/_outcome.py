"""What ``publish`` returns: ``Published`` or ``PublishFailed``, which you can await to include the async consumers."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from typing import TYPE_CHECKING, Any, cast

from ._data import ConsumerCancelled

if TYPE_CHECKING:
    from collections.abc import Generator

type Result = asyncio.Task[None] | Exception | None
"""What one consumer came to: its running task, its failure, or ``None``."""


class _Outcome(Awaitable["Published | PublishFailed"]):
    """What ``publish`` returns. Await it to wait for the async consumers of that one event."""

    _results: list[Result]

    def __await__(self) -> Generator[Any, None, Published | PublishFailed]:
        return self._settle().__await__()

    async def _settle(self) -> Published | PublishFailed:
        tasks = [result for result in self._results if isinstance(result, asyncio.Task)]
        if tasks:
            await asyncio.wait(tasks)  # Unlike gather, it leaves the consumers running if the publisher is cancelled.
        return outcome_of([task_result(r) if isinstance(r, asyncio.Task) else r for r in self._results])


class Published(list[None], _Outcome):
    """No consumer has failed so far. Holds one ``None`` per consumer."""


class PublishFailed(ExceptionGroup[Exception], _Outcome):
    """The failures so far."""


def outcome_of(results: list[Result]) -> Published | PublishFailed:
    """Give the failures in ``results``. A task that is still in there counts as not failed."""
    failures = [result for result in results if isinstance(result, Exception)]
    outcome = PublishFailed("consumers failed", failures) if failures else Published([None] * len(results))
    outcome._results = results  # noqa: SLF001 # Private to this module.
    return outcome


def task_result(task: asyncio.Task[None]) -> Exception | None:
    """Return the failure of a finished task."""
    if task.cancelled():
        return ConsumerCancelled("the consumer was cancelled before it finished")
    return cast("Exception | None", task.exception())
