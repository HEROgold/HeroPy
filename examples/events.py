"""Shops publish orders, a mailer handles them, and an audit log sees every event."""

from __future__ import annotations

from dataclasses import dataclass, field

from herogold.events import Event, EventData, default_bus, subscribe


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

    def order(self, order_id: int) -> None:
        self.placed.publish(OrderPlaced(order_id))


class Mailer:
    sent = Event[MailSent]()

    @subscribe(OrderPlaced)
    def send(self, data: OrderPlaced) -> None:
        print("mailer: order", data.order_id)
        self.sent.publish(MailSent(data.order_id))


@dataclass
class AuditLog:
    lines: list[str] = field(default_factory=list)

    def write(self, data: EventData) -> None:
        self.lines.append(repr(data))


def main() -> None:
    north, south = Shop("north"), Shop("south")
    mailer, audit_log = Mailer(), AuditLog()

    default_bus.subscribe(EventData, audit_log.write)  # every event from any object
    default_bus.register(mailer)  # OrderPlaced from any object
    north.placed.subscribe(lambda data: print("north only: order", data.order_id))

    north.order(1)
    south.order(2)
    print("audit:", audit_log.lines)


if __name__ == "__main__":
    main()
