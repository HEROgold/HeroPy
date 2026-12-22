"""Who hears an event, and what happens when a consumer fails."""

from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from weakref import WeakMethod

from ._data import ConsumerFailed, EventData
from ._delivery import Delivery, report_unhandled

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from types import MethodType

    from ._data import Consumer
    from ._outcome import Published, PublishFailed


@dataclass(frozen=True, eq=False)
class _Subscription:
    """One consumer of one event class on a bus."""

    event: type[EventData]
    consumer: Callable[[], Consumer[Any] | None]
    """Returns the consumer, or ``None`` once its object is gone."""


class EventBus:
    """The place all events go through. It hands each one to the consumers of its class."""

    def __init__(self) -> None:
        """Create a bus without consumers."""
        self._subscriptions: list[_Subscription] = []
        self._delivery = Delivery(self._handle_failure)

    def subscribe[Data: EventData](self, event: type[Data], consumer: Consumer[Data]) -> None:
        """Call ``consumer`` for every ``event`` and its subclasses, so ``EventData`` means every event.

        The bus keeps ``consumer`` alive until you unsubscribe it, unless :func:`subscribe` already subscribed it.
        Subscribing the same consumer to the same event again changes nothing.
        """
        if not self._find(event, consumer):
            self._subscriptions.append(_Subscription(event, lambda: consumer))

    def unsubscribe[Data: EventData](self, event: type[Data], consumer: Consumer[Data]) -> None:
        """Undo :meth:`subscribe`. Does nothing if ``consumer`` isn't subscribed to ``event``."""
        for subscription in self._find(event, consumer):
            self._drop(subscription)

    def unregister(self, subscriber: object) -> None:
        """Unsubscribe every method of ``subscriber`` that is marked with :func:`subscribe`."""
        for subscription in tuple(self._subscriptions):
            weak = isinstance(subscription.consumer, WeakMethod)
            if weak and getattr(subscription.consumer(), "__self__", None) is subscriber:
                self._drop(subscription)

    def publish(self, data: EventData) -> Published | PublishFailed:
        """Call the sync consumers of ``data`` in the order they subscribed, then start the async ones.

        An async consumer needs a running event loop. Without one it fails with a ``RuntimeError``.

        Returns:
            A :class:`PublishFailed` group with the failures so far, or else :class:`Published`. It is returned rather
            than raised, so check for it. Await it to wait for the async consumers and get their failures too.

        """
        return self._publish_to(data, ())

    async def join(self, timeout: float | None = None) -> list[Consumer[Any]]:  # noqa: ASYNC109 # It cancels the consumers.
        """Wait until no async consumer of this bus is running, including those started meanwhile.

        After ``timeout`` seconds, cancel the ones still running and wait until they stop.

        Returns:
            The consumers that were cancelled.

        Raises:
            RuntimeError: If a consumer of this bus calls it, because it would wait for itself.

        """
        return await self._delivery.join(timeout)

    def _subscribe_weakly(self, event: type[EventData], consumer: MethodType) -> None:
        """Subscribe a bound method until its object is gone."""
        if self._find(event, consumer):
            return
        method = WeakMethod(consumer, lambda _: self._drop(subscription))
        subscription = _Subscription(event, method)
        self._subscriptions.append(subscription)

    def _find(self, event: type[EventData], consumer: Consumer[Any]) -> list[_Subscription]:
        """Return the subscriptions of ``consumer`` to ``event``."""
        # Compares bound methods, because equal WeakMethods can belong to different objects.
        return [s for s in tuple(self._subscriptions) if s.event is event and s.consumer() == consumer]

    def _drop(self, subscription: _Subscription) -> None:
        with suppress(ValueError):  # Already unsubscribed.
            self._subscriptions.remove(subscription)

    def _publish_to[Data: EventData](self, data: Data, own_consumers: Iterable[Consumer[Data]]) -> Published | PublishFailed:
        """Call ``own_consumers``, then the consumers on this bus. Each one is called once."""
        consumers: list[Consumer[Data]] = list(own_consumers)
        for subscription in tuple(self._subscriptions):
            if not isinstance(data, subscription.event):
                continue
            consumer = subscription.consumer()
            if consumer is not None and consumer not in consumers:
                consumers.append(consumer)
        return self._delivery.deliver(data, consumers)

    def _handle_failure(self, data: EventData, consumer: Consumer[Any], error: Exception) -> None:
        """Publish ``ConsumerFailed``, and report the failure if nobody subscribed to that."""
        if isinstance(data, ConsumerFailed):  # Publishing again could go on forever.
            report_unhandled(consumer, ExceptionGroup("a consumer of ConsumerFailed failed", [error, data.error]))
            return
        self.publish(ConsumerFailed(data, consumer, error))
        if not any(s.event is ConsumerFailed and s.consumer() is not None for s in tuple(self._subscriptions)):
            report_unhandled(consumer, error)


default_bus = EventBus()
"""The bus every ``Event`` uses unless it is given another one."""
