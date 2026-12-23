"""``Event``, the attribute that declares an event on a class."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Never, Self, overload

from herogold.protocols import Event as _PEvent

from ._bus import EventBus, default_bus
from ._consumers import ConsumerList
from ._data import EventData

if TYPE_CHECKING:
    from ._data import Consumer
    from ._outcome import Published, PublishFailed


class Event[Data: EventData]:
    """Declares an event on a class. Each instance gets its own :class:`BoundEvent`."""

    def __init__(self, bus: EventBus[EventData] = default_bus) -> None:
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
        """Return the event of ``instance``, or this declaration when read on the class.

        Raises:
            TypeError: If ``owner`` doesn't have a ``__dict__``, because the event needs one to store its consumers.

        """
        if instance is None:
            return self
        if not hasattr(instance, "__dict__"):
            msg = f"{owner.__name__} needs a __dict__ to have events, so add '__dict__' to its __slots__"
            raise TypeError(msg)
        attributes = vars(instance)
        if self._name not in attributes:
            attributes[self._name] = BoundEvent[EventData](self._bus)
        return attributes[self._name]

    def __set__(self, instance: object, value: Never) -> None:
        """Refuse assignment, which would drop the consumers.

        Raises:
            AttributeError: Always, because you can't assign to an event.

        """
        msg = f"can't assign to event {self._name!r}"
        raise AttributeError(msg)


class BoundEvent[Data: EventData](_PEvent[[Data], None]):
    """The event of one object. You get it by reading an :class:`Event` attribute.

    It implements ``herogold.protocols.Event[[Data], None]``.
    """

    def __init__(self, bus: EventBus[Data]) -> None:
        """Create an event without consumers that publishes through ``bus``."""
        self._bus = bus
        self._consumers = ConsumerList()

    def __deepcopy__(self, memo: dict[int, Any]) -> Self:
        """Return an event on the same bus without consumers, for the copied object."""
        return type(self)(self._bus)

    def subscribe(self, consumer: Consumer[Data], *, limit: int | None = None) -> None:
        """Call ``consumer`` when this object publishes. Subscribing it again changes nothing.

        ``limit`` works as in :meth:`EventBus.subscribe`. It goes before the limit ``consumer`` has on the bus.
        """
        self._bus._remember_loop()  # noqa: SLF001 # Private to this package.
        self._consumers.add(EventData, consumer, limit)

    def unsubscribe(self, consumer: Consumer[Data]) -> None:
        """Undo :meth:`subscribe`. Does nothing if ``consumer`` isn't subscribed."""
        self._consumers.remove(EventData, consumer)

    def publish(self, data: Data) -> Published | PublishFailed:
        """Call this object's consumers, then the bus's consumers of ``data``. Each one is called once.

        Sync and async consumers run as described in :meth:`EventBus.publish`, which also explains what this returns.
        """
        return self._bus._publish_to(data, self._consumers.that_hear(data))  # noqa: SLF001 # Private to this package.
