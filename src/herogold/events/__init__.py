"""Helpers for event driven architecture.

Declare an event as a class attribute, publish through it, and subscribe to one object or to the whole bus::

    @dataclass(frozen=True)
    class OrderPlaced(EventData):
        order_id: int

    class Shop:
        placed = Event[OrderPlaced]()

        def order(self) -> None:
            self.placed.publish(OrderPlaced(1))

    class Mailer:
        @subscribe(OrderPlaced)
        def send(self, data: OrderPlaced) -> None: ...

    mailer = Mailer()                         # hears OrderPlaced from any object
    shop.placed.subscribe(audit_log.write)    # OrderPlaced from this shop
    default_bus.subscribe(EventData, print)   # every event from any object

Creating a ``Mailer`` subscribes it. The bus doesn't keep it alive, so it hears events for as long as you hold it.

Sync consumers run one after another, in the thread that publishes. This module takes no locks. When several threads
publish, the same consumer can run in more than one of them at once, so it must be thread-safe.

Async consumers subscribe in the same way. Each one starts as an asyncio task once the sync consumers are done, and
``publish`` doesn't wait for it. Await what ``publish`` returns to wait for the async consumers of that event::

    shop.placed.publish(OrderPlaced(1))                  # fire and forget
    outcome = await shop.placed.publish(OrderPlaced(1))  # every failure, sync and async
    outcome = shop.placed.publish(OrderPlaced(1)).wait()  # the same, in a thread without an event loop

The bus also publishes each failure as :class:`ConsumerFailed`.

Where to look in this package:

- ``_data``: what an event carries, and what counts as a consumer.
- ``_event``: ``Event``, the attribute that declares an event on a class.
- ``_subscribe``: ``@subscribe``, and how a new object gets subscribed.
- ``_bus``: ``EventBus``, where all events go through, and what happens when a consumer fails.
- ``_consumers``: who listens to which events.
- ``_delivery``: how consumers are called, awaited and cancelled.
- ``_run``: one call of an async consumer, from start to end.
- ``_turns``: how an async consumer with a ``limit`` waits for its turn.
- ``_outcome``: what ``publish`` returns, and how to wait for the async consumers.
"""

from __future__ import annotations

from ._bus import EventBus, default_bus
from ._data import Consumer, ConsumerCancelled, ConsumerFailed, EventData
from ._event import BoundEvent, Event
from ._outcome import Published, PublishFailed
from ._subscribe import subscribe

__all__ = [
    "BoundEvent",
    "Consumer",
    "ConsumerCancelled",
    "ConsumerFailed",
    "Event",
    "EventBus",
    "EventData",
    "PublishFailed",
    "Published",
    "default_bus",
    "subscribe",
]
