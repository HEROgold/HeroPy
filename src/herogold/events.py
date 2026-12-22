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

Consumers run one after another, in the thread that publishes. This module takes no locks. When several threads
publish, the same consumer can run in more than one of them at once, so it must be thread-safe.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from inspect import getattr_static
from typing import TYPE_CHECKING, Any, Never, Protocol, Self, cast, overload
from weakref import WeakMethod

from herogold.errors import with_exception, with_exception_group

if TYPE_CHECKING:
    from collections.abc import Iterable
    from types import MethodType

__all__ = ["BoundEvent", "Consumer", "Event", "EventBus", "EventData", "default_bus", "subscribe"]

type Consumer[Data] = Callable[[Data], None]

_MARK = "_herogold_event"


@dataclass(frozen=True)
class EventData:
    """Base class for what an event carries. Subclasses must be frozen dataclasses too."""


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

    def publish(self, data: EventData) -> Iterable[None] | ExceptionGroup[Exception]:
        """Call every consumer of ``data`` in the order they subscribed.

        Returns:
            An ``ExceptionGroup`` with the exception of each consumer that failed, or else one ``None`` per consumer.
            It is returned rather than raised, so check for it.

        """
        return self._route(data, ())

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

    def _route[Data: EventData](
        self,
        data: Data,
        own_consumers: Iterable[Consumer[Data]],
    ) -> Iterable[None] | ExceptionGroup[Exception]:
        """Call ``own_consumers``, then the consumers on this bus. Each one is called once."""
        consumers: list[Consumer[Data]] = list(own_consumers)
        for subscription in tuple(self._subscriptions):
            if not isinstance(data, subscription.event):
                continue
            consumer = subscription.consumer()
            if consumer is not None and consumer not in consumers:
                consumers.append(consumer)
        # with_exception_group takes the exceptions out of the values, but ty can't infer that.
        return cast("Iterable[None] | ExceptionGroup[Exception]", _call_all(data, consumers))


class SubscribeDecorator[Data: EventData](Protocol):
    """Decorator returned by :func:`subscribe`. It accepts only methods that take ``Data``."""

    def __call__[S](self, method: Callable[[S, Data], None], /) -> Callable[[S, Data], None]:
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

    def publish(self, data: Data) -> Iterable[None] | ExceptionGroup[Exception]:
        """Call this object's consumers, then the bus's consumers of ``data``. Each one is called once.

        Returns:
            An ``ExceptionGroup`` with the exception of each consumer that failed, or else one ``None`` per consumer.
            It is returned rather than raised, so check for it.

        """
        return self._bus._route(data, self._consumers)  # noqa: SLF001 # _route is private to this module.


default_bus = EventBus()
"""The bus every :class:`Event` uses unless it is given another one."""


class _MarkedMethod:
    """Stands in for a method until its class exists, to learn which class that is."""

    def __init__(self, method: Callable[..., None], event: type[EventData], bus: EventBus) -> None:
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

    def mark[S](method: Callable[[S, Data], None], /) -> Callable[[S, Data], None]:
        # The class body only sees the marker. __set_name__ puts the method itself back.
        return cast("Callable[[S, Data], None]", _MarkedMethod(method, event, bus))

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


@with_exception_group
def _call_all[Data: EventData](data: Data, consumers: Iterable[Consumer[Data]]) -> Iterable[Exception | None]:
    return [with_exception(consumer)(data) for consumer in consumers]
