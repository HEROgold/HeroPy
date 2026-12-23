"""Tests publishing from threads that have no event loop."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from dataclasses import dataclass, field
from threading import Event as ThreadEvent
from threading import get_ident
from typing import TYPE_CHECKING

import pytest

from herogold.events import ConsumerCancelled, ConsumerFailed, Event, EventBus, EventData, PublishFailed, subscribe

if TYPE_CHECKING:
    from collections.abc import Callable

    from herogold.events import Published


@dataclass(frozen=True)
class OrderPlaced(EventData):
    order_id: int


@dataclass
class Recorder:
    """Records which thread each call ran in."""

    sync_threads: list[int] = field(default_factory=list)
    async_threads: list[int] = field(default_factory=list)
    orders: list[int] = field(default_factory=list)

    def hear(self, data: OrderPlaced) -> None:
        self.sync_threads.append(get_ident())

    async def hear_async(self, data: OrderPlaced) -> None:
        await asyncio.sleep(0)
        self.async_threads.append(get_ident())
        self.orders.append(data.order_id)


def ignore(_data: EventData) -> None: ...


def fail(_data: OrderPlaced) -> None:
    msg = "sync"
    raise ValueError(msg)


async def fail_async(_data: OrderPlaced) -> None:
    await asyncio.sleep(0)
    msg = "async"
    raise ConnectionError(msg)


def failures(outcome: Published | PublishFailed) -> list[str]:
    return [str(error) for error in outcome.exceptions] if isinstance(outcome, PublishFailed) else []


def in_new_thread[T](work: Callable[[], T]) -> T:
    """Run ``work`` in a thread, and block this one until it is done."""
    with ThreadPoolExecutor(1) as pool:
        return pool.submit(work).result(timeout=10)


def test_sync_consumers_run_in_the_thread_and_async_ones_on_the_loop() -> None:
    async def main() -> None:
        bus, recorder = EventBus(), Recorder()
        bus.subscribe(OrderPlaced, recorder.hear)
        bus.subscribe(OrderPlaced, recorder.hear_async)

        def work() -> int:
            assert bus.publish(OrderPlaced(1)).wait(timeout=5) == [None, None]
            return get_ident()

        worker = await asyncio.to_thread(work)
        assert recorder.sync_threads == [worker]
        assert recorder.async_threads == [get_ident()]
        assert worker != get_ident()

    asyncio.run(main())


def test_wait_gives_every_failure() -> None:
    heard: list[str] = []

    async def main() -> None:
        bus = EventBus()
        bus.subscribe(OrderPlaced, fail_async)
        bus.subscribe(OrderPlaced, fail)

        def consumer(failed: ConsumerFailed[OrderPlaced]) -> None:
            heard.append(str(failed.error))

        # pyrefly: ignore[bad-argument-type]
        bus.subscribe(ConsumerFailed, consumer)

        def work() -> None:
            outcome = bus.publish(OrderPlaced(1))
            assert failures(outcome) == ["sync"]
            result = outcome.wait(timeout=5)
            assert failures(result) == ["async", "sync"]
            assert sorted(heard) == ["async", "sync"]

        await asyncio.to_thread(work)

    asyncio.run(main())


def test_wait_times_out_and_leaves_the_consumer_running() -> None:
    async def main() -> None:
        bus, go, done = EventBus(), asyncio.Event(), []

        async def slow(data: OrderPlaced) -> None:
            await go.wait()
            done.append(data)

        bus.subscribe(OrderPlaced, slow)

        def work() -> None:
            with pytest.raises(TimeoutError, match="1 async consumers"):
                bus.publish(OrderPlaced(1)).wait(timeout=0.01)

        await asyncio.to_thread(work)
        go.set()
        await bus.join()
        assert done == [OrderPlaced(1)]

    asyncio.run(main())


def test_wait_refuses_to_block_a_loop() -> None:
    async def main() -> None:
        outcome = EventBus().publish(OrderPlaced(1))
        with pytest.raises(RuntimeError, match="await the outcome"):
            outcome.wait()

    asyncio.run(main())


def test_wait_without_async_consumers_returns_at_once() -> None:
    bus = EventBus()
    bus.subscribe(OrderPlaced, lambda _: None)
    assert bus.publish(OrderPlaced(1)).wait() == [None]


def test_async_consumer_sees_the_context_of_the_publishing_thread() -> None:
    request: ContextVar[str] = ContextVar("request", default="unset")
    seen: list[str] = []

    async def read(_data: OrderPlaced) -> None:
        seen.append(request.get())

    async def main() -> None:
        bus = EventBus()
        bus.subscribe(OrderPlaced, read)

        def work() -> None:
            request.set("thread")
            bus.publish(OrderPlaced(1)).wait(timeout=5)

        await asyncio.to_thread(work)

    asyncio.run(main())
    assert seen == ["thread"]


def by_subscribing(bus: EventBus) -> object:
    return bus.subscribe(EventData, ignore)


def by_subscribing_to_an_object(bus: EventBus) -> object:
    class Shop:
        placed = Event[OrderPlaced](bus)

    return Shop().placed.subscribe(ignore)


def by_creating_an_object(bus: EventBus) -> object:
    class Mailer:
        @subscribe(OrderPlaced, bus)
        def send(self, data: OrderPlaced) -> None: ...

    return Mailer()


def by_publishing(bus: EventBus) -> object:
    return bus.publish(EventData())


async def by_joining(bus: EventBus) -> object:
    return await bus.join()


@pytest.mark.parametrize(
    "use",
    [by_subscribing, by_subscribing_to_an_object, by_creating_an_object, by_publishing, by_joining],
)
def test_using_the_bus_on_a_loop_makes_it_remember_that_loop(use: Callable[[EventBus], object]) -> None:
    bus, recorder = EventBus(), Recorder()
    bus.subscribe(OrderPlaced, recorder.hear_async)  # No loop runs yet.

    async def main() -> None:
        used = use(bus)
        if asyncio.iscoroutine(used):
            await used
        await asyncio.to_thread(lambda: bus.publish(OrderPlaced(1)).wait(timeout=5))

    asyncio.run(main())
    assert recorder.orders == [1]


def test_bus_that_never_saw_a_loop_fails_the_async_consumer() -> None:
    fresh = EventBus()
    fresh.subscribe(OrderPlaced, Recorder().hear_async)
    # pyrefly: ignore[bad-argument-type]
    fresh.subscribe(ConsumerFailed, ignore)

    async def main() -> None:
        [error] = failures(await asyncio.to_thread(fresh.publish, OrderPlaced(1)))
        assert "needs a running event loop" in error

    asyncio.run(main())


def test_next_loop_takes_over_when_the_first_one_stopped() -> None:
    fresh, recorder = EventBus(), Recorder()
    fresh.subscribe(ConsumerFailed, ignore)

    async def main(order_id: int) -> None:
        fresh.subscribe(OrderPlaced, recorder.hear_async)
        await asyncio.to_thread(lambda: fresh.publish(OrderPlaced(order_id)).wait(timeout=5))

    asyncio.run(main(1))
    [error] = failures(fresh.publish(OrderPlaced(2)))
    assert "needs a running event loop" in error
    asyncio.run(main(3))
    assert recorder.orders == [1, 3]


def test_short_loop_in_a_thread_does_not_replace_the_remembered_one() -> None:
    async def main() -> None:
        fresh, recorder = EventBus(), Recorder()
        fresh.subscribe(OrderPlaced, recorder.hear_async)

        async def publish_here() -> int:
            await fresh.publish(OrderPlaced(1))
            return get_ident()

        worker = await asyncio.to_thread(lambda: asyncio.run(publish_here()))
        await asyncio.to_thread(lambda: fresh.publish(OrderPlaced(2)).wait(timeout=5))
        assert recorder.async_threads == [worker, get_ident()]

    asyncio.run(main())


@pytest.mark.parametrize("limit", [None, 1, 3])
def test_events_from_many_threads_are_all_heard_once(limit: int | None) -> None:
    async def main() -> None:
        fresh, recorder = EventBus(), Recorder()
        fresh.subscribe(OrderPlaced, recorder.hear_async, limit=limit)

        def work(start: int) -> None:
            for order_id in range(start, start + 50):
                fresh.publish(OrderPlaced(order_id))

        await asyncio.gather(*(asyncio.to_thread(work, start) for start in range(0, 400, 50)))
        assert await fresh.join(timeout=10) == []
        assert sorted(recorder.orders) == list(range(400))

    asyncio.run(main())


def test_join_waits_for_an_event_a_thread_just_handed_over() -> None:
    async def main() -> None:
        fresh, recorder = EventBus(), Recorder()
        fresh.subscribe(OrderPlaced, recorder.hear_async)
        in_new_thread(lambda: fresh.publish(OrderPlaced(1)))  # Blocks the loop, so nothing has started yet.
        assert recorder.orders == []
        assert await fresh.join() == []
        assert recorder.orders == [1]

    asyncio.run(main())


def test_closed_loop_does_not_leave_a_thread_waiting() -> None:
    fresh, recorder = EventBus(), Recorder()
    outcomes: list[Published | PublishFailed] = []
    loop = asyncio.new_event_loop()

    def publish_and_stop() -> None:
        fresh.subscribe(OrderPlaced, recorder.hear_async)
        outcomes.append(in_new_thread(lambda: fresh.publish(OrderPlaced(1))))
        loop.stop()  # Before the loop starts the consumer.

    loop.call_soon(publish_and_stop)
    loop.run_forever()
    loop.close()
    settled = outcomes[0].wait(timeout=5)
    assert isinstance(settled, PublishFailed)
    assert [type(error) for error in settled.exceptions] == [ConsumerCancelled]
    assert recorder.orders == []


def test_thread_gets_the_outcome_of_a_consumer_that_join_cancels() -> None:
    async def main() -> None:
        asyncio.get_running_loop().set_exception_handler(lambda *_: None)
        fresh, started = EventBus(), ThreadEvent()

        async def stuck(_data: OrderPlaced) -> None:
            started.set()
            await asyncio.Event().wait()

        fresh.subscribe(OrderPlaced, stuck)
        waiting = asyncio.create_task(asyncio.to_thread(lambda: fresh.publish(OrderPlaced(1)).wait(timeout=5)))
        await asyncio.to_thread(started.wait, 5)
        assert await fresh.join(timeout=0) == [stuck]
        settled = await waiting
        assert isinstance(settled, PublishFailed)
        assert [type(error) for error in settled.exceptions] == [ConsumerCancelled]

    asyncio.run(main())
