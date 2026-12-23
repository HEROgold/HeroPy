"""Who listens to which events."""

from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
from typing import TYPE_CHECKING
from weakref import WeakMethod

from ._turns import Turns

if TYPE_CHECKING:
    from collections.abc import Callable, Generator
    from types import MethodType

    from ._data import Consumer, EventData


@dataclass(frozen=True, eq=False)
class _Subscription[Data: EventData]:
    """One consumer of one event class."""

    event: type[Data]
    consumer: Callable[[], Consumer[Data] | None]
    """Returns the consumer, or ``None`` once its object is gone."""
    turns: Turns | None


@dataclass(frozen=True)
class Listener[Data: EventData]:
    """A consumer that hears an event, and the turns it has to wait for if its subscription has a limit."""

    consumer: Consumer[Data]
    turns: Turns | None


class ConsumerList[Data: EventData]:
    """Consumers and the event class each one listens to, in the order they were added."""

    def __init__(self) -> None:
        """Create an empty list."""
        self._subscriptions: list[_Subscription[Data]] = []

    def add(self, event: type[Data], consumer: Consumer[Data], limit: int | None) -> None:
        """Add ``consumer`` and keep it alive. Adding it again for the same event changes nothing."""
        turns = _turns(limit)
        if not self._find(event, consumer):
            self._subscriptions.append(_Subscription(event, _holder(consumer), turns))

    def add_weakly(self, event: type[Data], consumer: MethodType, limit: int | None) -> None:
        """Add a bound method until its object is gone."""
        if self._find(event, consumer):
            return

        def drop(_: object) -> None:
            self._drop(subscription)

        method = WeakMethod(consumer, drop)
        subscription = _Subscription(event, method, _turns(limit))
        self._subscriptions.append(subscription)

    def remove(self, event: type[Data], consumer: Consumer[Data]) -> None:
        """Undo ``add``. Does nothing if ``consumer`` isn't in the list for ``event``."""
        for subscription in self._find(event, consumer):
            self._drop(subscription)

    def remove_weak_methods_of(self, subscriber: _Subscription[Data]) -> None:
        """Remove every method of ``subscriber`` that was added weakly."""
        for subscription in tuple(self._subscriptions):
            match subscription.consumer:
                case WeakMethod() as method if getattr(method(), "__self__", None) is subscriber:
                    self._drop(subscription)

    def that_hear(self, data: EventData) -> Generator[Listener[Data]]:
        """Return the consumers of ``data``'s class and its base classes, each one once."""
        consumers: list[Consumer[Data]] = []
        for subscription in tuple(self._subscriptions):
            if not isinstance(data, subscription.event):
                continue
            consumer = subscription.consumer()
            if consumer is not None and consumer not in consumers:
                consumers.append(consumer)
                yield Listener(consumer, subscription.turns)

    def has(self, event: type[EventData]) -> bool:
        """Return whether a consumer listens to ``event`` itself, not only to a base class."""
        return any(s.event is event and s.consumer() is not None for s in tuple(self._subscriptions))

    def _find(self, event: type[Data], consumer: Consumer[Data]) -> list[_Subscription]:
        # Compares bound methods, because equal WeakMethods can belong to different objects.
        return [s for s in tuple(self._subscriptions) if s.event is event and s.consumer() == consumer]

    def _drop(self, subscription: _Subscription) -> None:
        with suppress(ValueError):  # Already removed.
            self._subscriptions.remove(subscription)


def _turns(limit: int | None) -> Turns | None:
    return None if limit is None else Turns(limit)


def _holder[Data: EventData](consumer: Consumer[Data]) -> Callable[[], Consumer[Data]]:
    """Return a getter that keeps ``consumer`` alive."""

    def get() -> Consumer[Data]:
        return consumer

    return get
