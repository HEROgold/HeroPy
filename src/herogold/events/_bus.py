"""Where all events go through, and what happens when a consumer fails."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ._consumers import ConsumerList
from ._data import ConsumerFailed, EventData
from ._delivery import Delivery, report_unhandled

if TYPE_CHECKING:
    from types import MethodType

    from ._consumers import Listener
    from ._data import Consumer
    from ._outcome import Published, PublishFailed


class EventBus:
    """The place all events go through. It hands each one to the consumers of its class."""

    def __init__(self) -> None:
        """Create a bus without consumers."""
        self._consumers = ConsumerList()
        self._delivery = Delivery(self._handle_failure)

    def subscribe[Data: EventData](
        self,
        event: type[Data],
        consumer: Consumer[Data],
        *,
        limit: int | None = None,
    ) -> None:
        """Call ``consumer`` for every ``event`` and its subclasses, so ``EventData`` means every event.

        The bus keeps ``consumer`` alive until you unsubscribe it, unless :func:`subscribe` already subscribed it.
        Subscribing the same consumer to the same event again changes nothing.

        With a ``limit``, an async consumer handles at most that many events of this subscription at once. The others
        wait, in the order they were published. It does nothing for a sync consumer.
        """
        self._remember_loop()
        self._consumers.add(event, consumer, limit)

    def unsubscribe[Data: EventData](self, event: type[Data], consumer: Consumer[Data]) -> None:
        """Undo :meth:`subscribe`. Does nothing if ``consumer`` isn't subscribed to ``event``."""
        self._consumers.remove(event, consumer)

    def unregister(self, subscriber: object) -> None:
        """Unsubscribe every method of ``subscriber`` that is marked with :func:`subscribe`."""
        self._consumers.remove_weak_methods_of(subscriber)

    def publish(self, data: EventData) -> Published | PublishFailed:
        """Call the sync consumers of ``data`` in the order they subscribed, then start the async ones.

        Async consumers run on the event loop of this thread. In a thread without one, they run on the loop this bus was
        last used on. If that isn't running either, they fail with a ``RuntimeError``.

        Returns:
            A :class:`PublishFailed` group with the failures so far, or else :class:`Published`. It is returned rather
            than raised, so check for it. Await it, or call its ``wait`` in a thread, to get the failures
            of the async consumers too.

        """
        return self._publish_to(data, [])

    async def join(self, timeout: float | None = None) -> list[Consumer[Any]]:  # noqa: ASYNC109 # It cancels the consumers.
        """Wait until no async consumer of this bus is running, including those started meanwhile.

        After ``timeout`` seconds, cancel the ones still running and wait until they stop.

        Returns:
            The consumers that were cancelled.

        Raises:
            RuntimeError: If a consumer of this bus calls it, because it would wait for itself.

        """
        return await self._delivery.join(timeout)

    def _subscribe_weakly(self, event: type[EventData], consumer: MethodType, limit: int | None) -> None:
        """Subscribe a bound method until its object is gone."""
        self._remember_loop()
        self._consumers.add_weakly(event, consumer, limit)

    def _remember_loop(self) -> None:
        """Remember the loop that runs in this thread, for events that other threads publish."""
        self._delivery.remember_loop()

    def _publish_to(self, data: EventData, own: list[Listener]) -> Published | PublishFailed:
        """Call the ``own`` consumers of an object's event, then the ones on this bus. Each one is called once."""
        already = [listener.consumer for listener in own]
        others = [listener for listener in self._consumers.that_hear(data) if listener.consumer not in already]
        return self._delivery.deliver(data, own + others)

    def _handle_failure(self, data: EventData, consumer: Consumer[Any], error: Exception) -> None:
        """Publish ``ConsumerFailed``, and report the failure if nobody subscribed to that."""
        if isinstance(data, ConsumerFailed):  # Publishing again could go on forever.
            report_unhandled(consumer, ExceptionGroup("a consumer of ConsumerFailed failed", [error, data.error]))
            return
        self.publish(ConsumerFailed(data, consumer, error))
        if not self._consumers.has(ConsumerFailed):
            report_unhandled(consumer, error)


default_bus = EventBus()
"""The bus every ``Event`` uses unless it is given another one."""
