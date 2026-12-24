"""Who listens to which events."""

from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from weakref import WeakMethod

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import MethodType

    from ._data import Consumer, EventData


@dataclass(frozen=True, eq=False)
class _Subscription:
    """One consumer of one event class."""

    event: type[EventData]
    consumer: Callable[[], Consumer[Any] | None]
    """Returns the consumer, or ``None`` once its object is gone."""


class ConsumerList:
    """Consumers and the event class each one listens to, in the order they were added."""

    def __init__(self) -> None:
        """Create an empty list."""
        self._subscriptions: list[_Subscription] = []

    def add(self, event: type[EventData], consumer: Consumer[Any]) -> None:
        """Add ``consumer`` and keep it alive. Adding it again for the same event changes nothing."""
        if not self._find(event, consumer):
            self._subscriptions.append(_Subscription(event, lambda: consumer))

    def add_weakly(self, event: type[EventData], consumer: MethodType) -> None:
        """Add a bound method until its object is gone."""
        if self._find(event, consumer):
            return
        method = WeakMethod(consumer, lambda _: self._drop(subscription))
        subscription = _Subscription(event, method)
        self._subscriptions.append(subscription)

    def remove(self, event: type[EventData], consumer: Consumer[Any]) -> None:
        """Undo ``add``. Does nothing if ``consumer`` isn't in the list for ``event``."""
        for subscription in self._find(event, consumer):
            self._drop(subscription)

    def remove_weak_methods_of(self, subscriber: object) -> None:
        """Remove every method of ``subscriber`` that was added weakly."""
        for subscription in tuple(self._subscriptions):
            weak = isinstance(subscription.consumer, WeakMethod)
            if weak and getattr(subscription.consumer(), "__self__", None) is subscriber:
                self._drop(subscription)

    def that_hear(self, data: EventData) -> list[Consumer[Any]]:
        """Return the consumers of ``data``'s class and its base classes, each one once."""
        consumers: list[Consumer[Any]] = []
        for subscription in tuple(self._subscriptions):
            if not isinstance(data, subscription.event):
                continue
            consumer = subscription.consumer()
            if consumer is not None and consumer not in consumers:
                consumers.append(consumer)
        return consumers

    def has(self, event: type[EventData]) -> bool:
        """Return whether a consumer listens to ``event`` itself, not only to a base class."""
        return any(s.event is event and s.consumer() is not None for s in tuple(self._subscriptions))

    def _find(self, event: type[EventData], consumer: Consumer[Any]) -> list[_Subscription]:
        # Compares bound methods, because equal WeakMethods can belong to different objects.
        return [s for s in tuple(self._subscriptions) if s.event is event and s.consumer() == consumer]

    def _drop(self, subscription: _Subscription) -> None:
        with suppress(ValueError):  # Already removed.
            self._subscriptions.remove(subscription)
