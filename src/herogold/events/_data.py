"""What an event carries, and what counts as a consumer."""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any

from herogold.errors import HerogoldError

type Consumer[Data] = Callable[[Data], Coroutine[Any, Any, None] | None]


@dataclass(frozen=True)
class EventData:
    """Base class for what an event carries. Subclasses must be frozen dataclasses too."""


@dataclass(frozen=True)
class ConsumerFailed(EventData):
    """A consumer raised ``error`` while it handled ``event``. The bus publishes this for every failure."""

    event: EventData
    consumer: Consumer[Any]
    error: Exception


class ConsumerCancelled(HerogoldError):  # noqa: N818 # Named after asyncio's cancellation, which isn't a failure.
    """An async consumer was cancelled before it finished, for example by :meth:`EventBus.join`."""
