"""Type-checker example for ``herogold.events``. Checked with ``ty`` and pyrefly, not run by pytest.

Each ``ignore`` comment marks a line that must be an error.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, assert_type

from herogold.events import BoundEvent, Event, EventBus, EventData, Published, PublishFailed, default_bus, subscribe

if TYPE_CHECKING:
    from herogold import protocols


@dataclass(frozen=True)
class OrderPlaced(EventData):
    order_id: int


@dataclass(frozen=True)
class UserLeft(EventData):
    name: str


class Shop:
    placed = Event[OrderPlaced]()


class Mailer:
    @subscribe(OrderPlaced)
    def send(self, data: OrderPlaced) -> None: ...
    def write(self, data: EventData) -> None: ...
    def left(self, data: UserLeft) -> None: ...
    @subscribe(OrderPlaced, limit=1)
    async def later(self, data: OrderPlaced) -> None: ...
    async def left_later(self, data: UserLeft) -> None: ...


class OwnBus:
    @subscribe(EventData, bus=EventBus())
    def write(self, data: EventData) -> None: ...


class WrongMark:
    @subscribe(OrderPlaced)  # ty: ignore[invalid-argument-type]  # pyrefly: ignore[bad-argument-type]
    def left(self, data: UserLeft) -> None: ...

    @subscribe(OrderPlaced)  # ty: ignore[invalid-argument-type]  # pyrefly: ignore[bad-argument-type]
    async def left_later(self, data: UserLeft) -> None: ...


def correct_use(shop: Shop, mailer: Mailer, bus: EventBus) -> None:
    assert_type(shop.placed, BoundEvent[OrderPlaced])
    assert_type(Shop.placed, Event[OrderPlaced])
    _event: protocols.Event[[OrderPlaced], None] = shop.placed
    shop.placed.subscribe(mailer.send)
    shop.placed.subscribe(mailer.write)
    shop.placed.subscribe(mailer.later)
    bus.subscribe(OrderPlaced, mailer.later, limit=5)
    assert_type(shop.placed.publish(OrderPlaced(1)), Published | PublishFailed)
    assert_type(bus.publish(OrderPlaced(1)), Published | PublishFailed)
    bus.subscribe(OrderPlaced, mailer.send)
    bus.subscribe(EventData, mailer.write)


async def correct_await(shop: Shop) -> None:
    assert_type(await shop.placed.publish(OrderPlaced(1)), Published | PublishFailed)


def wrong_use(shop: Shop, mailer: Mailer, bus: EventBus[OrderPlaced]) -> None:
    shop.placed.subscribe(mailer.left)  # ty: ignore[invalid-argument-type]  # pyrefly: ignore[bad-argument-type]
    shop.placed.subscribe(mailer.left_later)  # ty: ignore[invalid-argument-type]  # pyrefly: ignore[bad-argument-type]
    bus.subscribe(OrderPlaced, mailer.left_later)  # ty: ignore[invalid-argument-type]  # pyrefly: ignore[bad-argument-type]
    shop.placed.publish(UserLeft("x"))  # ty: ignore[invalid-argument-type]  # pyrefly: ignore[bad-argument-type]
    shop.placed = BoundEvent[OrderPlaced](default_bus)  # ty: ignore[invalid-assignment, invalid-argument-type]  # pyrefly: ignore[bad-argument-type]
    bus.subscribe(OrderPlaced, mailer.left)  # ty: ignore[invalid-argument-type]  # pyrefly: ignore[bad-argument-type]

    list(shop.placed.publish(OrderPlaced(1)))  # ty: ignore[invalid-argument-type]  # pyrefly: ignore[bad-argument-type]
    bus.publish(5)  # ty: ignore[invalid-argument-type]  # pyrefly: ignore[bad-argument-type]
