"""Tests async consumers, ``ConsumerFailed`` and ``EventBus.join``. The sync behaviour is in ``test_events.py``."""

from __future__ import annotations

import asyncio
import gc
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import partial
from threading import Thread
from typing import TYPE_CHECKING, Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from herogold.events import ConsumerCancelled, ConsumerFailed, Event, EventBus, EventData, Published, PublishFailed, subscribe

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine


@dataclass(frozen=True)
class OrderPlaced(EventData):
    order_id: int


@dataclass
class Reports:
    """What the loop's exception handler received."""

    contexts: list[dict[str, Any]] = field(default_factory=list)

    @property
    def exceptions(self) -> list[Exception]:
        return [context["exception"] for context in self.contexts if "exception" in context]


class AsyncCallable:
    async def __call__(self, data: EventData) -> None:
        await fail_async(data)


def run(main: Callable[[Reports], Coroutine[Any, Any, None]]) -> Reports:
    """Run ``main`` in a new loop and return what reached the loop's exception handler."""
    reports = Reports()

    async def with_handler() -> None:
        asyncio.get_running_loop().set_exception_handler(lambda _, context: reports.contexts.append(context))
        await main(reports)

    asyncio.run(with_handler())
    return reports


def ignore(_data: EventData) -> None: ...


def fail_sync(_data: EventData) -> None:
    msg = "sync"
    raise ValueError(msg)


async def fail_async(_data: EventData) -> None:
    await asyncio.sleep(0)
    msg = "async"
    raise ConnectionError(msg)


async def wait_forever(_data: EventData) -> None:
    await asyncio.Event().wait()


def failures(outcome: Published | PublishFailed) -> list[str]:
    return [str(error) for error in outcome.exceptions] if isinstance(outcome, PublishFailed) else []


def test_sync_consumers_finish_before_async_ones_start() -> None:
    calls: list[str] = []

    class Shop:
        placed = Event[OrderPlaced](EventBus())

    async def later(_data: OrderPlaced) -> None:
        calls.append("async")

    async def main(_: Reports) -> None:
        shop = Shop()
        shop.placed.subscribe(later)
        shop.placed.subscribe(lambda _: calls.append("sync"))
        outcome = shop.placed.publish(OrderPlaced(1))
        calls.append("returned")
        assert await outcome == [None, None]

    run(main)
    assert calls == ["sync", "returned", "async"]


def test_async_consumers_run_at_the_same_time() -> None:
    async def main(_: Reports) -> None:
        bus, both_started = EventBus(), asyncio.Barrier(2)

        async def meet(_data: OrderPlaced) -> None:
            await both_started.wait()

        async def meet_too(_data: OrderPlaced) -> None:
            await both_started.wait()

        bus.subscribe(OrderPlaced, meet)
        bus.subscribe(OrderPlaced, meet_too)
        async with asyncio.timeout(5):
            assert await bus.publish(OrderPlaced(1)) == [None, None]

    run(main)


def test_async_consumer_sees_the_publishers_context() -> None:
    request: ContextVar[str] = ContextVar("request", default="unset")
    seen: list[str] = []

    async def read(_data: OrderPlaced) -> None:
        seen.append(request.get())

    async def main(_: Reports) -> None:
        bus = EventBus()
        bus.subscribe(OrderPlaced, read)
        request.set("first")
        outcome = bus.publish(OrderPlaced(1))
        request.set("second")
        await outcome

    run(main)
    assert seen == ["first"]


def test_awaiting_the_outcome_adds_the_async_failures() -> None:
    heard: list[ConsumerFailed] = []

    async def main(_: Reports) -> None:
        bus = EventBus()
        bus.subscribe(OrderPlaced, fail_async)
        bus.subscribe(OrderPlaced, fail_sync)
        bus.subscribe(ConsumerFailed, heard.append)
        outcome = bus.publish(OrderPlaced(1))
        assert failures(outcome) == ["sync"]
        assert failures(await outcome) == ["async", "sync"]
        assert failures(await outcome) == ["async", "sync"]

    assert run(main).contexts == []
    assert [(f.event, f.consumer, str(f.error)) for f in heard] == [
        (OrderPlaced(1), fail_sync, "sync"),
        (OrderPlaced(1), fail_async, "async"),
    ]


@given(st.lists(st.tuples(st.booleans(), st.booleans()), max_size=8))
def test_every_failure_reaches_the_publisher_and_consumer_failed_once(kinds: list[tuple[bool, bool]]) -> None:
    """Each pair says whether a consumer is async and whether it fails."""
    heard: list[str] = []

    def make(number: int, *, is_async: bool, fails: bool) -> Callable[[OrderPlaced], Coroutine[Any, Any, None] | None]:
        def handle(_data: OrderPlaced) -> None:
            if fails:
                raise ValueError(number)

        async def handle_async(data: OrderPlaced) -> None:
            await asyncio.sleep(0)
            handle(data)

        return handle_async if is_async else handle

    async def main(_: Reports) -> None:
        bus = EventBus()
        for number, (is_async, fails) in enumerate(kinds):
            bus.subscribe(OrderPlaced, make(number, is_async=is_async, fails=fails))
        bus.subscribe(ConsumerFailed, lambda failed: heard.append(str(failed.error)))
        outcome = bus.publish(OrderPlaced(1))
        assert failures(outcome) == [str(n) for n, (is_async, fails) in enumerate(kinds) if fails and not is_async]
        assert failures(await outcome) == [str(n) for n, (_, fails) in enumerate(kinds) if fails]

    assert run(main).contexts == []
    assert sorted(heard) == [str(n) for n, (_, fails) in enumerate(kinds) if fails]


def test_failure_nobody_subscribed_to_goes_to_the_loop_once() -> None:
    events: list[EventData] = []

    async def main(_: Reports) -> None:
        bus = EventBus()
        bus.subscribe(OrderPlaced, fail_sync)
        bus.subscribe(OrderPlaced, fail_async)
        bus.subscribe(EventData, events.append)  # Hears the failures, but isn't meant to handle them.
        await bus.publish(OrderPlaced(1))

    assert [str(e) for e in run(main).exceptions] == ["sync", "async"]
    assert [type(e) for e in events] == [OrderPlaced, ConsumerFailed, ConsumerFailed]


def test_failure_without_a_loop_goes_to_the_logger(caplog: pytest.LogCaptureFixture) -> None:
    bus = EventBus()
    bus.subscribe(OrderPlaced, fail_sync)
    bus.publish(OrderPlaced(1))
    [record] = caplog.records
    assert record.name == "herogold.events"
    assert record.exc_info
    assert isinstance(record.exc_info[1], ValueError)


@pytest.mark.parametrize("reporter", [fail_sync, fail_async])
def test_failing_reporter_is_reported_with_the_original_and_not_published(
    reporter: Callable[[EventData], Coroutine[Any, Any, None] | None],
) -> None:
    events: list[EventData] = []

    def original(_data: OrderPlaced) -> None:
        msg = "original"
        raise KeyError(msg)

    async def main(_: Reports) -> None:
        bus = EventBus()
        bus.subscribe(OrderPlaced, original)
        bus.subscribe(ConsumerFailed, reporter)
        bus.subscribe(EventData, events.append)
        bus.publish(OrderPlaced(1))
        await bus.join()

    [group] = run(main).exceptions
    assert isinstance(group, ExceptionGroup)
    assert [type(e) for e in group.exceptions] == [ValueError if reporter is fail_sync else ConnectionError, KeyError]
    assert [type(e) for e in events] == [OrderPlaced, ConsumerFailed]


def test_async_consumer_without_a_loop_fails_and_sync_ones_still_run() -> None:
    bus, seen, heard = EventBus(), [], []
    bus.subscribe(OrderPlaced, wait_forever)
    bus.subscribe(OrderPlaced, seen.append)
    bus.subscribe(ConsumerFailed, heard.append)
    outcome = bus.publish(OrderPlaced(1))
    assert isinstance(outcome, PublishFailed)
    [error] = outcome.exceptions
    assert isinstance(error, RuntimeError)
    assert "wait_forever is async" in str(error)
    assert seen == [OrderPlaced(1)]
    assert [f.error for f in heard] == [error]


def test_thread_can_publish_on_the_loop() -> None:
    async def main(_: Reports) -> None:
        bus, loop, heard = EventBus(), asyncio.get_running_loop(), asyncio.Event()

        async def consumer(_data: OrderPlaced) -> None:
            heard.set()

        bus.subscribe(OrderPlaced, consumer)
        Thread(target=lambda: loop.call_soon_threadsafe(bus.publish, OrderPlaced(1))).start()
        async with asyncio.timeout(5):
            await heard.wait()

    run(main)


def returns_coroutine(data: EventData) -> Coroutine[Any, Any, None]:
    return fail_async(data)


@pytest.mark.parametrize(
    "consumer",
    [fail_async, partial(fail_async), returns_coroutine, AsyncCallable(), AsyncCallable().__call__],
    ids=["function", "partial", "returns a coroutine", "object", "method"],
)
def test_async_is_detected_from_what_the_consumer_returns(consumer: Callable[[EventData], Coroutine[Any, Any, None]]) -> None:
    async def main(_: Reports) -> None:
        bus = EventBus()
        bus.subscribe(OrderPlaced, consumer)
        bus.subscribe(ConsumerFailed, ignore)
        assert failures(await bus.publish(OrderPlaced(1))) == ["async"]

    run(main)


def test_cancelling_a_waiting_publisher_leaves_the_consumers_running() -> None:
    async def main(_: Reports) -> None:
        bus, go, done = EventBus(), asyncio.Event(), []

        async def consumer(data: OrderPlaced) -> None:
            await go.wait()
            done.append(data)

        async def publisher() -> None:
            await bus.publish(OrderPlaced(1))

        bus.subscribe(OrderPlaced, consumer)
        task = asyncio.create_task(publisher())
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        go.set()
        await bus.join()
        assert done == [OrderPlaced(1)]

    run(main)


def test_join_waits_for_consumers_started_by_other_consumers() -> None:
    done: list[int] = []

    async def main(_: Reports) -> None:
        bus = EventBus()

        async def chain(data: OrderPlaced) -> None:
            await asyncio.sleep(0)
            if data.order_id < 3:
                bus.publish(OrderPlaced(data.order_id + 1))
            done.append(data.order_id)

        bus.subscribe(OrderPlaced, chain)
        bus.publish(OrderPlaced(1))
        assert await bus.join() == []

    run(main)
    assert done == [1, 2, 3]


def test_join_cancels_at_the_timeout_and_names_the_cancelled_consumers() -> None:
    heard: list[ConsumerFailed] = []

    async def stubborn(_data: OrderPlaced) -> None:
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            await asyncio.sleep(0)

    async def main(_: Reports) -> None:
        bus = EventBus()
        bus.subscribe(OrderPlaced, wait_forever)
        bus.subscribe(OrderPlaced, stubborn)
        bus.subscribe(ConsumerFailed, heard.append)
        outcome = bus.publish(OrderPlaced(1))
        assert await bus.join(timeout=0.01) == [wait_forever]
        settled = await outcome
        assert isinstance(settled, PublishFailed)
        assert [type(e) for e in settled.exceptions] == [ConsumerCancelled]

    [context] = run(main).contexts
    assert "wait_forever" in context["message"]
    assert "stubborn" not in context["message"]
    assert heard == []


def test_join_without_running_consumers_returns_at_once() -> None:
    async def main(_: Reports) -> None:
        assert await EventBus().join() == []

    run(main)


def test_consumer_cannot_join_its_own_bus() -> None:
    async def main(_: Reports) -> None:
        bus = EventBus()

        async def joins(_data: OrderPlaced) -> None:
            await bus.join()

        bus.subscribe(OrderPlaced, joins)
        bus.subscribe(ConsumerFailed, ignore)
        [message] = failures(await bus.publish(OrderPlaced(1)))
        assert "can't join its own bus" in message

    run(main)


def test_running_async_method_keeps_its_object_until_it_is_done() -> None:
    bus, done = EventBus(), []

    class Mailer:
        @subscribe(OrderPlaced, bus)
        async def send(self, data: OrderPlaced) -> None:
            await asyncio.sleep(0)
            done.append(data)

    async def main(_: Reports) -> None:
        mailer = Mailer()
        bus.publish(OrderPlaced(1))
        del mailer
        gc.collect()
        await bus.join()
        gc.collect()
        assert bus.publish(OrderPlaced(2)) == []

    run(main)
    assert done == [OrderPlaced(1)]
