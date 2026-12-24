"""Tests ``limit``, which caps how many events one async consumer handles at once."""

from __future__ import annotations

import asyncio
import gc
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pytest
from hypothesis import given
from hypothesis import strategies as st

from herogold.events import Event, EventBus, EventData, PublishFailed, subscribe

if TYPE_CHECKING:
    from collections.abc import Callable


@dataclass(frozen=True)
class Edited(EventData):
    number: int


@dataclass(frozen=True)
class Saved(EventData):
    number: int


@dataclass
class Counter:
    """A consumer that records how many of its calls run at the same time, and the order they finish in."""

    active: int = 0
    peak: int = 0
    done: list[int] = field(default_factory=list)

    async def save(self, data: Edited) -> None:
        self.active += 1
        self.peak = max(self.peak, self.active)
        for _ in range(10 - data.number % 10):  # Earlier events take longer.
            await asyncio.sleep(0)
        self.active -= 1
        self.done.append(data.number)


class Document:
    edited = Event[Edited](EventBus())


def publish_and_join(bus: EventBus, count: int) -> None:
    async def main() -> None:
        for number in range(count):
            bus.publish(Edited(number))
        assert await bus.join() == []

    asyncio.run(main())


@given(limit=st.integers(1, 6), count=st.integers(0, 12))
def test_at_most_limit_calls_run_at_once_and_none_are_lost(limit: int, count: int) -> None:
    bus, counter = EventBus(), Counter()
    bus.subscribe(Edited, counter.save, limit=limit)
    publish_and_join(bus, count)
    assert counter.peak == min(limit, count)
    assert sorted(counter.done) == list(range(count))


def test_limit_of_one_keeps_the_order_and_no_limit_does_not() -> None:
    bus, one, unlimited = EventBus(), Counter(), Counter()
    bus.subscribe(Edited, one.save, limit=1)
    bus.subscribe(Edited, unlimited.save)
    publish_and_join(bus, 5)
    assert one.done == [0, 1, 2, 3, 4]
    assert unlimited.done == [4, 3, 2, 1, 0]
    assert unlimited.peak == 5


def test_each_object_of_a_marked_class_has_its_own_limit() -> None:
    bus = EventBus()

    class Marked(Counter):
        @subscribe(Edited, bus, limit=2)
        async def hear(self, data: Edited) -> None:
            await self.save(data)

    counters = Marked(), Marked()
    publish_and_join(bus, 6)
    assert [counter.peak for counter in counters] == [2, 2]


def test_limit_on_an_objects_event_goes_before_the_one_on_the_bus() -> None:
    bus, counter = EventBus(), Counter()

    class Document:
        edited = Event[Edited](bus)

    async def main() -> None:
        document = Document()
        document.edited.subscribe(counter.save, limit=1)
        bus.subscribe(Edited, counter.save, limit=4)
        for number in range(5):
            document.edited.publish(Edited(number))
        await bus.join()

    asyncio.run(main())
    assert counter.peak == 1
    assert len(counter.done) == 5


def test_limited_consumer_can_await_an_event_with_another_consumer() -> None:
    async def main() -> None:
        bus, saved = EventBus(), []

        async def save(data: Edited) -> None:
            await bus.publish(Saved(data.number))

        async def record(data: Saved) -> None:
            await asyncio.sleep(0)
            saved.append(data.number)

        bus.subscribe(Edited, save, limit=1)
        bus.subscribe(Saved, record, limit=1)
        async with asyncio.timeout(5):
            await bus.publish(Edited(1))
        assert saved == [1]

    asyncio.run(main())


def test_failure_gives_the_turn_to_the_next_event() -> None:
    async def main() -> None:
        bus, seen = EventBus(), []

        async def fail_first(data: Edited) -> None:
            seen.append(data.number)
            await asyncio.sleep(0)
            if data.number == 0:
                raise ValueError(data.number)

        asyncio.get_running_loop().set_exception_handler(lambda *_: None)
        bus.subscribe(Edited, fail_first, limit=1)
        first, second = bus.publish(Edited(0)), bus.publish(Edited(1))
        async with asyncio.timeout(5):
            assert isinstance(await first, PublishFailed)
            assert await second == [None]
        assert seen == [0, 1]

    asyncio.run(main())


def test_limit_works_in_every_loop() -> None:
    bus, counter = EventBus(), Counter()
    bus.subscribe(Edited, counter.save, limit=2)
    publish_and_join(bus, 5)
    publish_and_join(bus, 5)
    assert counter.peak == 2
    assert len(counter.done) == 10


def test_join_cancels_consumers_that_wait_for_their_turn() -> None:
    started: list[int] = []

    async def stuck(data: Edited) -> None:
        started.append(data.number)
        await asyncio.Event().wait()

    async def main() -> None:
        asyncio.get_running_loop().set_exception_handler(lambda *_: None)
        bus = EventBus()
        bus.subscribe(Edited, stuck, limit=1)
        for number in range(3):
            bus.publish(Edited(number))
        assert await bus.join(timeout=0.01) == [stuck, stuck, stuck]

    asyncio.run(main())
    assert started == [0]


def test_consumers_cancelled_before_their_first_step_leave_no_warning() -> None:
    bus, counter = EventBus(), Counter()
    bus.subscribe(Edited, counter.save, limit=1)

    async def main() -> None:
        bus.publish(Edited(1))
        for task in asyncio.all_tasks() - {asyncio.current_task()}:
            task.cancel()
        assert await bus.join() == []

    asyncio.run(main())
    gc.collect()
    assert counter.done == []


def test_limit_does_nothing_for_a_sync_consumer() -> None:
    bus, seen = EventBus(), []
    bus.subscribe(Edited, seen.append, limit=1)
    bus.publish(Edited(1))
    bus.publish(Edited(2))
    assert seen == [Edited(1), Edited(2)]


async def ignore(_data: Edited) -> None: ...


@pytest.mark.parametrize(
    "subscribe_with",
    [
        lambda limit: EventBus().subscribe(Edited, ignore, limit=limit),
        lambda limit: Document().edited.subscribe(ignore, limit=limit),
        lambda limit: subscribe(Edited, limit=limit),
    ],
    ids=["bus", "event", "decorator"],
)
@pytest.mark.parametrize("limit", [0, -1])
def test_limit_below_one_is_rejected(subscribe_with: Callable[[int], object], limit: int) -> None:
    with pytest.raises(ValueError, match=f"at least 1, not {limit}"):
        subscribe_with(limit)
