"""Shops publish orders, a mailer handles them, and an audit log sees every event."""

from __future__ import annotations

from dataclasses import dataclass, field

from herogold.events import Event, EventData, subscribe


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
        outcome = self.placed.publish(OrderPlaced(order_id))
        if isinstance(outcome, ExceptionGroup):
            print(f"{self.name}: order {order_id} had failures:", outcome.exceptions)


class Mailer:
    sent = Event[MailSent]()

    @subscribe(OrderPlaced)  # from any object
    def send(self, data: OrderPlaced) -> None:
        print("mailer: order", data.order_id)
        outcome = self.sent.publish(MailSent(data.order_id))
        if isinstance(outcome, ExceptionGroup):
            raise outcome  # Hands the failures to whoever published OrderPlaced.


@dataclass
class AuditLog:
    lines: list[str] = field(default_factory=list)

    @subscribe(EventData)  # every event from any object
    def write(self, data: EventData) -> None:
        self.lines.append(repr(data))


def main() -> None:
    north, south = Shop("north"), Shop("south")
    audit_log, _mailer = AuditLog(), Mailer()  # creating them subscribes them, for as long as they exist

    north.placed.subscribe(lambda data: print("north only: order", data.order_id))

    north.order(1)
    south.order(2)
    print("audit:", audit_log.lines)


if __name__ == "__main__":
    main()
