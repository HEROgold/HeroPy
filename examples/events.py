"""Shops publish orders, a mailer handles them, a webhook calls out, and an audit log sees every event."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from herogold.events import ConsumerFailed, Event, EventData, PublishFailed, default_bus, subscribe


@dataclass(frozen=True)
class OrderPlaced(EventData):
    order_id: int


@dataclass(frozen=True)
class MailSent(EventData):
    order_id: int


@dataclass
class Shop:
    name: str
    placed = Event[OrderPlaced]()

    async def order(self, order_id: int) -> None:
        outcome = await self.placed.publish(OrderPlaced(order_id))
        if isinstance(outcome, PublishFailed):
            print(f"{self.name}: order {order_id} had failures:", outcome.exceptions)


class Mailer:
    sent = Event[MailSent]()

    @subscribe(OrderPlaced)  # from any object
    def send(self, data: OrderPlaced) -> None:
        print("mailer: order", data.order_id)
        outcome = self.sent.publish(MailSent(data.order_id))
        if isinstance(outcome, PublishFailed):
            raise outcome  # Hands the failures to whoever published OrderPlaced.


class Webhook:
    @subscribe(OrderPlaced)
    async def call(self, data: OrderPlaced) -> None:
        await asyncio.sleep(0.1)
        if data.order_id == 2:  # noqa: PLR2004
            msg = "webhook is down"
            raise ConnectionError(msg)
        print("webhook: order", data.order_id)


class FailureLog:
    @subscribe(ConsumerFailed)  # every failure, whoever published
    def write(self, failed: ConsumerFailed) -> None:
        print("failure log:", repr(failed.error))


@dataclass
class AuditLog:
    lines: list[str] = field(default_factory=list)

    @subscribe(EventData)  # every event from any object
    def write(self, data: EventData) -> None:
        self.lines.append(repr(data))


async def main() -> None:
    north, south = Shop("north"), Shop("south")
    audit_log = AuditLog()  # creating an object subscribes it, for as long as it exists
    _others = Mailer(), Webhook(), FailureLog()

    north.placed.subscribe(lambda data: print("north only: order", data.order_id))

    await north.order(1)
    await south.order(2)
    north.placed.publish(OrderPlaced(3))  # doesn't wait for the webhook
    await default_bus.join(timeout=5)
    print("audit:", audit_log.lines)


if __name__ == "__main__":
    asyncio.run(main())
