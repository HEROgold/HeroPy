"""Helpers for event driven architecture.

Declare an event as a class attribute, publish through it, and subscribe to one object or to the whole bus::

    @dataclass(frozen=True)
    class OrderPlaced(EventData):
        order_id: int

    class Shop:
        placed = Event[OrderPlaced]()

        def order(self) -> None:
            self.placed.publish(OrderPlaced(1))

    shop.placed.subscribe(mailer.send)                 # OrderPlaced from this shop
    default_bus.register(mailer)                       # OrderPlaced from any object
    default_bus.subscribe(EventData, audit_log.write)  # every event from any object

Consumers run one after another, in the thread that publishes. This module takes no locks. When several threads
publish, the same consumer can run in more than one of them at once, so it must be thread-safe.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from inspect import getattr_static
from typing import TYPE_CHECKING, Any, Never, Protocol, Self, overload

from herogold.errors import with_exception, with_exception_group

if TYPE_CHECKING:
    from collections.abc import Iterable

__all__ = ["BoundEvent", "Consumer", "Event", "EventBus", "EventData", "default_bus", "subscribe"]

type Consumer[Data] = Callable[[Data], None]

_MARK = "_herogold_event"


@dataclass(frozen=True)
class EventData:
    """Base class for what an event carries. Subclasses must be frozen dataclasses too."""


class EventBus:
    """The place all events go through. It hands each one to the consumers of its class."""

    def __init__(self) -> None:
        """Create a bus without consumers."""
        self._consumers: list[tuple[type[EventData], Consumer[Any]]] = []

    def subscribe[Data: EventData](self, event: type[Data], consumer: Consumer[Data]) -> None:
        """Call ``consumer`` for every ``event`` and its subclasses, so ``EventData`` means every event.

        Subscribing the same consumer to the same event again changes nothing.
        """
        if (event, consumer) not in self._consumers:
            self._consumers.append((event, consumer))

    def unsubscribe[Data: EventData](self, event: type[Data], consumer: Consumer[Data]) -> None:
        """Undo :meth:`subscribe`. Does nothing if ``consumer`` isn't subscribed to ``event``."""
        if (event, consumer) in self._consumers:
            self._consumers.remove((event, consumer))

    def register(self, subscriber: object) -> None:
        """Subscribe every method of ``subscriber`` that is marked with :func:`subscribe`.

        Raises:
            TypeError: If no method is marked.

        """
        marked = _marked_consumers(subscriber)
        if not marked:
            msg = f"{type(subscriber).__name__} has no methods marked with @subscribe"
            raise TypeError(msg)
        for event, consumer in marked:
            self.subscribe(event, consumer)

    def unregister(self, subscriber: object) -> None:
        """Undo :meth:`register`."""
        for event, consumer in _marked_consumers(subscriber):
            self.unsubscribe(event, consumer)

    def publish(self, data: EventData) -> None:
        """Call every consumer of ``data`` in the order they subscribed.

        Raises:
            ExceptionGroup: After all consumers ran, with the exception of each one that failed.

        """
        self._route(data, ())

    def _route[Data: EventData](self, data: Data, own_consumers: Iterable[Consumer[Data]]) -> None:
        """Call ``own_consumers``, then the consumers on this bus. Each one is called once."""
        consumers: list[Consumer[Data]] = list(own_consumers)
        for event, consumer in self._consumers:
            if isinstance(data, event) and consumer not in consumers:
                consumers.append(consumer)
        outcome = _call_all(data, consumers)
        if isinstance(outcome, ExceptionGroup):
            raise outcome


class SubscribeDecorator[Data: EventData](Protocol):
    """Decorator returned by :func:`subscribe`. It accepts only methods that take ``Data``."""

    def __call__[S](self, method: Callable[[S, Data], None], /) -> Callable[[S, Data], None]:
        """Mark ``method`` and return it."""
        ...


class BoundEvent[Data: EventData]:
    """The event of one object. You get it by reading an :class:`Event` attribute."""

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

    def publish(self, data: Data) -> None:
        """Call this object's consumers, then the bus's consumers of ``data``. Each one is called once.

        Raises:
            ExceptionGroup: After all consumers ran, with the exception of each one that failed.

        """
        self._bus._route(data, self._consumers)  # noqa: SLF001 # _route is private to this module.


def subscribe[Data: EventData](event: type[Data]) -> SubscribeDecorator[Data]:
    """Mark a method as a consumer of ``event``, for :meth:`EventBus.register` to find.

    A subclass that overrides the method has to mark its own version.
    """

    def mark[S](method: Callable[[S, Data], None], /) -> Callable[[S, Data], None]:
        setattr(method, _MARK, event)
        return method

    return mark


def _marked_consumers(subscriber: object) -> list[tuple[type[EventData], Consumer[Any]]]:
    """Return the marked methods of ``subscriber``, in the order its classes define them."""
    cls = type(subscriber)
    names = dict.fromkeys(name for base in reversed(cls.__mro__) for name in vars(base))
    marks = ((name, getattr(getattr_static(cls, name), _MARK, None)) for name in names)
    return [(event, getattr(subscriber, name)) for name, event in marks if event is not None]


default_bus = EventBus()
"""The bus every :class:`Event` uses unless it is given another one."""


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


@with_exception_group
def _call_all[Data: EventData](data: Data, consumers: Iterable[Consumer[Data]]) -> Iterable[Exception | None]:
    return [with_exception(consumer)(data) for consumer in consumers]
