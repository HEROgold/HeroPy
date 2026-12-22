from __future__ import annotations

import gc
from copy import deepcopy
from dataclasses import dataclass, field
from threading import Thread, get_ident
from typing import Self

import pytest

from herogold.events import Event, EventBus, EventData, default_bus, subscribe


@dataclass(frozen=True)
class OrderPlaced(EventData):
    order_id: int


@dataclass(frozen=True)
class RushOrderPlaced(OrderPlaced):
    pass


@dataclass(frozen=True)
class UserLeft(EventData):
    name: str


bus = EventBus()


@dataclass(frozen=True)
class Shop:
    title: str = "shop"
    placed = Event[OrderPlaced](bus)


@dataclass
class Mailer:
    seen: list[EventData] = field(default_factory=list)

    def send(self, data: OrderPlaced) -> None:
        self.seen.append(data)

    def write(self, data: EventData) -> None:
        self.seen.append(data)


@dataclass
class AutoMailer(Mailer):
    @subscribe(OrderPlaced, bus)
    def hear(self, data: OrderPlaced) -> None:
        self.seen.append(data)


def fail_value(data: EventData) -> None:
    raise ValueError(data)


def fail_key(data: EventData) -> None:
    raise KeyError(data)


def test_object_event_reaches_only_its_own_consumers() -> None:
    shop, other, mailer = Shop(), Shop(), Mailer()
    shop.placed.subscribe(mailer.send)
    shop.placed.publish(OrderPlaced(1))
    other.placed.publish(OrderPlaced(2))
    assert mailer.seen == [OrderPlaced(1)]


def test_marked_method_hears_its_event_from_every_object() -> None:
    mailer = AutoMailer()
    Shop().placed.publish(OrderPlaced(1))
    Shop().placed.publish(OrderPlaced(2))
    bus.publish(UserLeft("x"))
    assert mailer.seen == [OrderPlaced(1), OrderPlaced(2)]


def test_event_data_subscription_hears_every_event() -> None:
    log = Mailer()
    bus.subscribe(EventData, log.write)
    Shop().placed.publish(OrderPlaced(1))
    bus.publish(UserLeft("x"))
    assert log.seen == [OrderPlaced(1), UserLeft("x")]


def test_subscription_includes_subclasses_but_not_base_classes() -> None:
    orders, rush = Mailer(), Mailer()
    bus.subscribe(OrderPlaced, orders.write)
    bus.subscribe(RushOrderPlaced, rush.write)
    bus.publish(OrderPlaced(1))
    bus.publish(RushOrderPlaced(2))
    assert orders.seen == [OrderPlaced(1), RushOrderPlaced(2)]
    assert rush.seen == [RushOrderPlaced(2)]


def test_consumer_is_called_once_however_often_it_is_subscribed() -> None:
    shop, mailer = Shop(), AutoMailer()
    shop.placed.subscribe(mailer.hear)
    shop.placed.subscribe(mailer.hear)
    bus.subscribe(OrderPlaced, mailer.hear)
    bus.subscribe(EventData, mailer.hear)  # ty: ignore[invalid-argument-type]
    shop.placed.publish(OrderPlaced(1))
    assert mailer.seen == [OrderPlaced(1)]


def test_equal_subscribers_are_separate_consumers() -> None:
    first, second = AutoMailer(), AutoMailer()
    assert first == second
    bus.publish(OrderPlaced(1))
    assert first.seen == second.seen == [OrderPlaced(1)]


def test_failures_are_returned_as_one_group_after_all_consumers_ran() -> None:
    shop = Shop()
    shop.placed.subscribe(fail_value)
    bus.subscribe(OrderPlaced, fail_key)
    mailer = AutoMailer()
    outcome = shop.placed.publish(OrderPlaced(1))
    assert isinstance(outcome, ExceptionGroup)
    assert [type(e) for e in outcome.exceptions] == [ValueError, KeyError]
    assert mailer.seen == [OrderPlaced(1)]


def test_publish_returns_no_group_when_every_consumer_succeeds() -> None:
    shop, mailer = Shop(), Mailer()
    shop.placed.subscribe(mailer.send)
    assert shop.placed.publish(OrderPlaced(1)) == [None]
    assert bus.publish(OrderPlaced(1)) == []


def test_consumer_can_raise_the_group_of_an_event_it_publishes() -> None:
    def leave(_data: OrderPlaced) -> None:
        outcome = bus.publish(UserLeft("x"))
        if isinstance(outcome, ExceptionGroup):
            raise outcome

    bus.subscribe(OrderPlaced, leave)
    bus.subscribe(UserLeft, fail_value)
    outcome = bus.publish(OrderPlaced(1))
    assert isinstance(outcome, ExceptionGroup)
    [nested] = outcome.exceptions
    assert isinstance(nested, ExceptionGroup)
    assert [type(e) for e in nested.exceptions] == [ValueError]


def test_consumers_run_in_order_with_the_objects_own_first() -> None:
    calls: list[str] = []
    shop = Shop()
    bus.subscribe(EventData, lambda _: calls.append("bus 1"))
    bus.subscribe(OrderPlaced, lambda _: calls.append("bus 2"))
    shop.placed.subscribe(lambda _: calls.append("own"))
    shop.placed.publish(OrderPlaced(1))
    assert calls == ["own", "bus 1", "bus 2"]


def test_unsubscribe_and_unregister_stop_delivery() -> None:
    shop, mailer = Shop(), AutoMailer()
    shop.placed.subscribe(mailer.send)
    bus.subscribe(EventData, mailer.write)
    shop.placed.unsubscribe(mailer.send)
    bus.unsubscribe(EventData, mailer.write)
    bus.unregister(mailer)
    shop.placed.publish(OrderPlaced(1))
    assert mailer.seen == []


def test_unsubscribing_an_unknown_consumer_does_nothing() -> None:
    mailer = Mailer()
    Shop().placed.unsubscribe(mailer.send)
    bus.unsubscribe(OrderPlaced, mailer.send)
    bus.unregister(mailer)


def test_consumer_can_unsubscribe_itself_while_an_event_is_delivered() -> None:
    mailer = Mailer()

    def once(data: OrderPlaced) -> None:
        mailer.send(data)
        bus.unsubscribe(OrderPlaced, once)

    bus.subscribe(OrderPlaced, once)
    bus.subscribe(OrderPlaced, mailer.write)
    bus.publish(OrderPlaced(1))
    bus.publish(OrderPlaced(2))
    assert mailer.seen == [OrderPlaced(1), OrderPlaced(1), OrderPlaced(2)]


def test_bus_does_not_keep_a_marked_object_alive() -> None:
    mailer = AutoMailer()
    seen = mailer.seen
    del mailer
    gc.collect()
    bus.publish(OrderPlaced(1))
    assert seen == []
    assert bus._consumers._subscriptions == []


def test_copies_of_a_marked_object_are_subscribed_too() -> None:
    copied = deepcopy(AutoMailer())
    bus.publish(OrderPlaced(1))
    assert copied.seen == [OrderPlaced(1)]


def test_slotted_dataclass_needs_a_weakref_slot() -> None:
    @dataclass(slots=True)
    class Without:
        @subscribe(OrderPlaced, bus)
        def hear(self, data: OrderPlaced) -> None: ...

    @dataclass(slots=True, weakref_slot=True)
    class With:
        seen: list[EventData] = field(default_factory=list)

        @subscribe(OrderPlaced, bus)
        def hear(self, data: OrderPlaced) -> None:
            self.seen.append(data)

    with pytest.raises(TypeError, match="Without can't be weakly referenced"):
        Without()
    mailer = With()
    bus.publish(OrderPlaced(1))
    assert mailer.seen == [OrderPlaced(1)]


def test_marked_class_is_created_like_any_other() -> None:
    class Marked:
        @subscribe(OrderPlaced, bus)
        def hear(self, data: OrderPlaced) -> None: ...

    class Numbered:
        def __new__(cls, number: int) -> Self:
            self = super().__new__(cls)
            self.number = number
            return self

    class Both(Marked, Numbered):
        pass

    class Own(Numbered):
        def __new__(cls, number: int) -> Self:
            return super().__new__(cls, number + 1)

        @subscribe(OrderPlaced, bus)
        def hear(self, data: OrderPlaced) -> None: ...

    assert Both(1).number == 1
    assert Own(1).number == 2
    with pytest.raises(TypeError, match=r"Marked\(\) takes no arguments"):
        Marked(1)  # ty: ignore[too-many-positional-arguments]


def test_creating_an_object_subscribes_marked_methods_in_definition_order() -> None:
    calls: list[str] = []

    class Base:
        @subscribe(OrderPlaced, bus)
        def zulu(self, _data: OrderPlaced) -> None:
            calls.append("zulu")

        @subscribe(OrderPlaced, bus)
        def dropped(self, _data: OrderPlaced) -> None:
            calls.append("dropped")

    class Child(Base):
        def dropped(self, _data: OrderPlaced) -> None:
            calls.append("unmarked override")

        @subscribe(OrderPlaced, bus)
        def alpha(self, _data: OrderPlaced) -> None:
            calls.append("alpha")

    child = Child()
    bus.publish(OrderPlaced(1))
    assert calls == ["zulu", "alpha"]
    del child


def test_event_read_on_the_class_is_the_declaration() -> None:
    assert isinstance(Shop.placed, Event)


def test_event_cannot_be_assigned() -> None:
    class Plain:
        placed = Event[OrderPlaced](bus)

    with pytest.raises(AttributeError, match="placed"):
        Plain().placed = 1  # ty: ignore[invalid-assignment]


def test_slots_without_dict_are_rejected() -> None:
    class Slotted:
        __slots__ = ()
        placed = Event[OrderPlaced](bus)

    with pytest.raises(TypeError, match="Slotted needs a __dict__"):
        _ = Slotted().placed


def test_deepcopy_keeps_the_bus_and_drops_the_objects_consumers() -> None:
    shop, mailer, log = Shop(), Mailer(), Mailer()
    shop.placed.subscribe(mailer.send)
    bus.subscribe(EventData, log.write)
    deepcopy(shop).placed.publish(OrderPlaced(1))
    assert mailer.seen == []
    assert log.seen == [OrderPlaced(1)]


def test_events_use_default_bus_unless_given_another() -> None:
    class Plain:
        placed = Event[OrderPlaced]()

    log = Mailer()
    default_bus.subscribe(EventData, log.write)
    try:
        Shop().placed.publish(OrderPlaced(1))
        Plain().placed.publish(OrderPlaced(2))
    finally:
        default_bus.unsubscribe(EventData, log.write)
    assert log.seen == [OrderPlaced(2)]


def test_consumers_run_in_the_publishing_thread() -> None:
    threads: list[int] = []
    bus.subscribe(EventData, lambda _: threads.append(get_ident()))
    worker = Thread(target=lambda: Shop().placed.publish(OrderPlaced(1)))
    worker.start()
    worker.join()
    assert threads == [worker.ident]


@pytest.fixture(autouse=True)
def _empty_bus() -> None:
    bus._consumers._subscriptions.clear()
