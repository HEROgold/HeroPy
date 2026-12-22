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

The bus also publishes each failure as :class:`ConsumerFailed`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Coroutine
from contextlib import suppress
from dataclasses import dataclass
from inspect import getattr_static, iscoroutine
from logging import getLogger
from typing import TYPE_CHECKING, Any, Never, Protocol, Self, cast, overload
from weakref import WeakMethod

from herogold.errors import HerogoldError, with_exception

if TYPE_CHECKING:
    from collections.abc import Generator, Iterable
    from types import MethodType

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

logger = getLogger(__name__)

type Consumer[Data] = Callable[[Data], Coroutine[Any, Any, None] | None]
type _Result = asyncio.Task[Exception | None] | Exception | None
"""What one consumer came to: its running task, its failure, or ``None``."""

_MARK = "_herogold_event"


@dataclass(frozen=True)
class EventData:
    """Base class for what an event carries. Subclasses must be frozen dataclasses too."""


@dataclass(frozen=True)
class ConsumerFailed(EventData):
    """A consumer raised ``error`` while it handled ``event``. The bus publishes this for every failure."""

    event: EventData
    consumer: Consumer[Any]
    error: Exception


class ConsumerCancelled(HerogoldError):  # noqa: N818 # Named after asyncio's cancellation, which isn't a failure.
    """An async consumer was cancelled before it finished, for example by :meth:`EventBus.join`."""


class _Outcome(Awaitable["Published | PublishFailed"]):
    """What ``publish`` returns. Await it to wait for the async consumers of that one event."""

    _results: list[_Result]

    def __await__(self) -> Generator[Any, None, Published | PublishFailed]:
        return self._settle().__await__()

    async def _settle(self) -> Published | PublishFailed:
        tasks = [result for result in self._results if isinstance(result, asyncio.Task)]
        if tasks:
            await asyncio.wait(tasks)  # Unlike gather, it leaves the consumers running if the publisher is cancelled.
        return _outcome([_task_result(r) if isinstance(r, asyncio.Task) else r for r in self._results])


class Published(list[None], _Outcome):
    """No consumer has failed so far. Holds one ``None`` per consumer."""


class PublishFailed(ExceptionGroup[Exception], _Outcome):
    """The failures so far."""


@dataclass(frozen=True, eq=False)
class _Subscription:
    """One consumer of one event class on a bus."""

    event: type[EventData]
    consumer: Callable[[], Consumer[Any] | None]
    """Returns the consumer, or ``None`` once its object is gone."""


class EventBus:
    """The place all events go through. It hands each one to the consumers of its class."""

    def __init__(self) -> None:
        """Create a bus without consumers."""
        self._subscriptions: list[_Subscription] = []
        self._running: dict[asyncio.Task[Exception | None], Consumer[Any]] = {}

    def subscribe[Data: EventData](self, event: type[Data], consumer: Consumer[Data]) -> None:
        """Call ``consumer`` for every ``event`` and its subclasses, so ``EventData`` means every event.

        The bus keeps ``consumer`` alive until you unsubscribe it, unless :func:`subscribe` already subscribed it.
        Subscribing the same consumer to the same event again changes nothing.
        """
        if not self._find(event, consumer):
            self._subscriptions.append(_Subscription(event, lambda: consumer))

    def unsubscribe[Data: EventData](self, event: type[Data], consumer: Consumer[Data]) -> None:
        """Undo :meth:`subscribe`. Does nothing if ``consumer`` isn't subscribed to ``event``."""
        for subscription in self._find(event, consumer):
            self._drop(subscription)

    def unregister(self, subscriber: object) -> None:
        """Unsubscribe every method of ``subscriber`` that is marked with :func:`subscribe`."""
        for event, _, consumer in _marked_consumers(subscriber):
            self.unsubscribe(event, consumer)

    def publish(self, data: EventData) -> Published | PublishFailed:
        """Call the sync consumers of ``data`` in the order they subscribed, then start the async ones.

        An async consumer needs a running event loop. Without one it fails with a ``RuntimeError``.

        Returns:
            A :class:`PublishFailed` group with the failures so far, or else :class:`Published`. It is returned rather
            than raised, so check for it. Await it to wait for the async consumers and get their failures too.

        """
        return self._route(data, ())

    async def join(self, timeout: float | None = None) -> list[Consumer[Any]]:  # noqa: ASYNC109 # It cancels the consumers.
        """Wait until no async consumer of this bus is running, including those started meanwhile.

        After ``timeout`` seconds, cancel the ones still running and wait until they stop.

        Returns:
            The consumers that were cancelled.

        Raises:
            RuntimeError: If a consumer of this bus calls it, because it would wait for itself.

        """
        if asyncio.current_task() in self._running:
            msg = "a consumer can't join its own bus, because it would wait for itself"
            raise RuntimeError(msg)
        loop = asyncio.get_running_loop()
        deadline = None if timeout is None else loop.time() + timeout
        cancelled: list[Consumer[Any]] = []
        while running := {task: consumer for task, consumer in self._running.items() if task.get_loop() is loop}:
            remaining = None if deadline is None else max(0, deadline - loop.time())
            _, late = await asyncio.wait(running, timeout=remaining)
            for task in late:
                task.cancel()
            if late:
                await asyncio.wait(late)
            # A consumer can ignore the cancellation and finish anyway.
            cancelled += [consumer for task, consumer in running.items() if task in late and task.cancelled()]
        if cancelled:
            names = ", ".join(map(_name, cancelled))
            loop.call_exception_handler({"message": f"join timed out and cancelled {names}"})
        return cancelled

    def _subscribe_weakly(self, event: type[EventData], consumer: MethodType) -> None:
        """Subscribe a bound method until its object is gone."""
        if self._find(event, consumer):
            return
        method = WeakMethod(consumer, lambda _: self._drop(subscription))
        subscription = _Subscription(event, method)
        self._subscriptions.append(subscription)

    def _find(self, event: type[EventData], consumer: Consumer[Any]) -> list[_Subscription]:
        """Return the subscriptions of ``consumer`` to ``event``."""
        # Compares bound methods, because equal WeakMethods can belong to different objects.
        return [s for s in tuple(self._subscriptions) if s.event is event and s.consumer() == consumer]

    def _drop(self, subscription: _Subscription) -> None:
        with suppress(ValueError):  # Already unsubscribed.
            self._subscriptions.remove(subscription)

    def _route[Data: EventData](self, data: Data, own_consumers: Iterable[Consumer[Data]]) -> Published | PublishFailed:
        """Call ``own_consumers``, then the consumers on this bus. Each one is called once."""
        consumers: list[Consumer[Data]] = list(own_consumers)
        for subscription in tuple(self._subscriptions):
            if not isinstance(data, subscription.event):
                continue
            consumer = subscription.consumer()
            if consumer is not None and consumer not in consumers:
                consumers.append(consumer)

        # Calling an async consumer only makes its coroutine, so every sync consumer is done before any task starts.
        returned = [with_exception(consumer)(data) for consumer in consumers]
        results: list[_Result] = [
            self._start(value, consumer, data) if iscoroutine(value) else cast("Exception | None", value)
            for consumer, value in zip(consumers, returned, strict=True)
        ]
        for consumer, result in zip(consumers, results, strict=True):
            if isinstance(result, Exception):
                self._fail(data, consumer, result)
        return _outcome(results)

    def _start(self, coroutine: Coroutine[Any, Any, Any], consumer: Consumer[Any], data: EventData) -> _Result:
        loop = _running_loop()
        if loop is None:
            coroutine.close()
            return RuntimeError(f"{_name(consumer)} is async, so it needs a running event loop")

        def finish(task: asyncio.Task[Exception | None]) -> None:
            del self._running[task]
            if not task.cancelled() and (error := _task_result(task)):
                self._fail(data, consumer, error)

        task = loop.create_task(coroutine)
        self._running[task] = consumer  # The loop itself only keeps a weak reference to a task.
        task.add_done_callback(finish)
        return task

    def _fail(self, data: EventData, consumer: Consumer[Any], error: Exception) -> None:
        """Publish ``ConsumerFailed``, and report the failure if nobody subscribed to that."""
        if isinstance(data, ConsumerFailed):  # Publishing again could go on forever.
            _report(consumer, ExceptionGroup("a consumer of ConsumerFailed failed", [error, data.error]))
            return
        self._route(ConsumerFailed(data, consumer, error), ())
        if not any(s.event is ConsumerFailed and s.consumer() for s in tuple(self._subscriptions)):
            _report(consumer, error)


class SubscribeDecorator[Data: EventData](Protocol):
    """Decorator returned by :func:`subscribe`. It accepts only methods that take ``Data``."""

    def __call__[S, Return: Coroutine[Any, Any, None] | None](
        self,
        method: Callable[[S, Data], Return],
        /,
    ) -> Callable[[S, Data], Return]:
        """Mark ``method`` and return it."""
        ...


class BoundEvent[Data: EventData]:
    """The event of one object. You get it by reading an :class:`Event` attribute.

    It implements ``herogold.protocols.Event[[Data], None]``.
    """

    def __init__(self, bus: EventBus) -> None:
        """Create an event without consumers that publishes through ``bus``."""
        self._bus = bus
        self._consumers: list[Consumer[Data]] = []

    def __deepcopy__(self, memo: dict[int, Any]) -> Self:
        """Return an event on the same bus without consumers, for the copied object."""
        return type(self)(self._bus)

    def subscribe(self, consumer: Consumer[Data]) -> None:
        """Call ``consumer`` when this object publishes. Subscribing it again changes nothing."""
        if consumer not in self._consumers:
            self._consumers.append(consumer)

    def unsubscribe(self, consumer: Consumer[Data]) -> None:
        """Undo :meth:`subscribe`. Does nothing if ``consumer`` isn't subscribed."""
        if consumer in self._consumers:
            self._consumers.remove(consumer)

    def publish(self, data: Data) -> Published | PublishFailed:
        """Call this object's consumers, then the bus's consumers of ``data``. Each one is called once.

        Sync and async consumers run as described in :meth:`EventBus.publish`, which also explains what this returns.
        """
        return self._bus._route(data, self._consumers)  # noqa: SLF001 # _route is private to this module.


default_bus = EventBus()
"""The bus every :class:`Event` uses unless it is given another one."""


class _MarkedMethod:
    """Stands in for a method until its class exists, to learn which class that is."""

    def __init__(self, method: Callable[..., Any], event: type[EventData], bus: EventBus) -> None:
        self._method = method
        self._mark = (event, bus)

    def __set_name__(self, owner: type, name: str) -> None:
        """Put the method back on ``owner``, and make ``owner`` subscribe its new objects."""
        setattr(self._method, _MARK, self._mark)
        setattr(owner, name, self._method)
        if not isinstance(vars(owner).get("__new__"), _SubscribingNew):
            _subscribe_new_objects(owner)


class _SubscribingNew(staticmethod):
    """The ``__new__`` of a class with marked methods."""


class Event[Data: EventData]:
    """Declares an event on a class. Each instance gets its own :class:`BoundEvent`."""

    def __init__(self, bus: EventBus = default_bus) -> None:
        """Declare an event that publishes through ``bus``."""
        self._bus = bus

    def __set_name__(self, owner: type, name: str) -> None:
        """Remember the attribute name, which is also the key in the instance's ``__dict__``."""
        self._name = name

    @overload
    def __get__(self, instance: None, owner: type) -> Self: ...
    @overload
    def __get__(self, instance: object, owner: type) -> BoundEvent[Data]: ...
    def __get__(self, instance: object | None, owner: type) -> Self | BoundEvent[Data]:
        """Return the event of ``instance``, or this declaration when read on the class."""
        if instance is None:
            return self
        if not hasattr(instance, "__dict__"):
            msg = f"{owner.__name__} needs a __dict__ to have events, so add '__dict__' to its __slots__"
            raise TypeError(msg)
        attributes = vars(instance)
        if self._name not in attributes:
            attributes[self._name] = BoundEvent[Data](self._bus)
        return attributes[self._name]

    def __set__(self, instance: object, value: Never) -> None:
        """Refuse assignment, which would drop the consumers."""
        msg = f"can't assign to event {self._name!r}"
        raise AttributeError(msg)


def subscribe[Data: EventData](event: type[Data], bus: EventBus = default_bus) -> SubscribeDecorator[Data]:
    """Subscribe a method to ``event`` on ``bus``, for every object of its class.

    Each object is subscribed when it is created, and for as long as it exists. The bus doesn't keep it alive.
    A subclass that overrides the method has to mark its own version. Put this decorator above any others.
    """

    def mark[S, Return: Coroutine[Any, Any, None] | None](
        method: Callable[[S, Data], Return],
        /,
    ) -> Callable[[S, Data], Return]:
        # The class body only sees the marker. __set_name__ puts the method itself back.
        return cast("Callable[[S, Data], Return]", _MarkedMethod(method, event, bus))

    return mark


def _subscribe_new_objects(owner: type) -> None:
    """Wrap ``owner.__new__``. It is used rather than ``__init__``, which ``@dataclass`` writes afterwards."""
    own_new = owner.__new__ if "__new__" in vars(owner) else None

    def __new__(cls: type, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401, N807 # It stands in for any __new__.
        create = own_new or _next_new(cls, wrapped)
        if create is not object.__new__:
            instance = create(cls, *args, **kwargs)
        elif (args or kwargs) and cls.__init__ is object.__init__:
            msg = f"{cls.__name__}() takes no arguments"
            raise TypeError(msg)
        else:
            instance = object.__new__(cls)
        _subscribe_marked(instance)
        return instance

    wrapped = _SubscribingNew(__new__)
    type.__setattr__(owner, "__new__", wrapped)


def _next_new(cls: type, current: _SubscribingNew) -> Callable[..., Any]:
    """Return the ``__new__`` after ``current``, as ``super()`` would.

    ``super()`` needs the class itself, and ``@dataclass(slots=True)`` replaces that with a copy.
    """
    mro = cls.__mro__
    position = next(i for i, base in enumerate(mro) if vars(base).get("__new__") is current)
    return next(base.__new__ for base in mro[position + 1 :] if "__new__" in vars(base))


def _subscribe_marked(instance: object) -> None:
    for event, bus, consumer in _marked_consumers(instance):
        try:
            bus._subscribe_weakly(event, consumer)  # noqa: SLF001 # Private to this module.
        except TypeError as error:
            msg = (
                f"{type(instance).__name__} can't be weakly referenced, which @subscribe needs. "
                "Add '__weakref__' to its __slots__, or use @dataclass(slots=True, weakref_slot=True)"
            )
            raise TypeError(msg) from error


def _marked_consumers(subscriber: object) -> list[tuple[type[EventData], EventBus, MethodType]]:
    """Return the marked methods of ``subscriber``, in the order its classes define them."""
    cls = type(subscriber)
    names = dict.fromkeys(name for base in reversed(cls.__mro__) for name in vars(base))
    marks = ((name, getattr(getattr_static(cls, name), _MARK, None)) for name in names)
    return [(*mark, getattr(subscriber, name)) for name, mark in marks if mark is not None]


def _outcome(results: list[_Result]) -> Published | PublishFailed:
    """Give the failures in ``results``. A task that is still in there counts as not failed."""
    failures = [result for result in results if isinstance(result, Exception)]
    outcome = PublishFailed("consumers failed", failures) if failures else Published([None] * len(results))
    outcome._results = results  # noqa: SLF001 # Private to this module.
    return outcome


def _task_result(task: asyncio.Task[Exception | None]) -> Exception | None:
    """Return the failure of a finished task."""
    if task.cancelled():
        return ConsumerCancelled("the consumer was cancelled before it finished")
    # with_exception returns the error of an async function, but a lambda that returns a coroutine raises it.
    error = task.exception()
    return cast("Exception", error) if error else task.result()


def _report(consumer: Consumer[Any], error: Exception) -> None:
    """Report a failure nobody subscribed to. The loop's handler prints by default, and an app can replace it."""
    message = f"unhandled failure in consumer {_name(consumer)}"
    loop = _running_loop()
    if loop is None:
        logger.error(message, exc_info=error)
    else:
        loop.call_exception_handler({"message": message, "exception": error})


def _running_loop() -> asyncio.AbstractEventLoop | None:
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        return None


def _name(consumer: Consumer[Any]) -> str:
    return getattr(consumer, "__qualname__", repr(consumer))
