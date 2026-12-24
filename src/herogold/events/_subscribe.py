"""``@subscribe``, and how a new object gets subscribed.

1. The decorator puts a ``_MarkedMethod`` in the class body.
2. When the class exists, that puts the method back, marks it, and wraps the class's ``__new__``.
3. Each new object then subscribes its marked methods to their bus.
"""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from inspect import getattr_static
from typing import TYPE_CHECKING, Any, Protocol, cast

from ._bus import EventBus, default_bus
from ._data import EventData
from ._turns import check_limit

if TYPE_CHECKING:
    from types import MethodType

_MARK = "_herogold_event"


class SubscribeDecorator[Data: EventData](Protocol):
    """Decorator returned by :func:`subscribe`. It accepts only methods that take ``Data``."""

    def __call__[S, Return: Coroutine[EventData, EventData, None] | None](
        self,
        method: Callable[[S, Data], Return],
        /,
    ) -> Callable[[S, Data], Return]:
        """Mark ``method`` and return it."""
        ...


@dataclass(frozen=True)
class _Mark:
    """What ``@subscribe`` was called with."""

    event: type[EventData]
    bus: EventBus
    limit: int | None


class _MarkedMethod[S, Data: EventData, Return: Coroutine[EventData, EventData, None] | None]:
    """Stands in for a method until its class exists, to learn which class that is."""

    def __init__(self, method:  Callable[[S, Data], Return], mark: _Mark) -> None:
        self._method = method
        self._mark = mark

    def __set_name__(self, owner: type, name: str) -> None:
        """Put the method back on ``owner``, and make ``owner`` subscribe its new objects."""
        setattr(self._method, _MARK, self._mark)
        setattr(owner, name, self._method)
        if not isinstance(vars(owner).get("__new__"), _SubscribingNew):
            _subscribe_new_objects(owner)


class _SubscribingNew(staticmethod):
    """The ``__new__`` of a class with marked methods."""


def subscribe[Data: EventData](
    event: type[Data],
    bus: EventBus = default_bus,
    *,
    limit: int | None = None,
) -> SubscribeDecorator[Data]:
    """Subscribe a method to ``event`` on ``bus``, for every object of its class.

    Each object is subscribed when it is created, and for as long as it exists. The bus doesn't keep it alive.
    A subclass that overrides the method has to mark its own version. Put this decorator above any others.
    ``limit`` works as in :meth:`EventBus.subscribe`, and counts for each object separately.
    """
    check_limit(limit)

    def mark[S, Return: Coroutine[EventData, EventData, None] | None](
        method: Callable[[S, Data], Return],
        /,
    ) -> Callable[[S, Data], Return]:
        # The class body only sees the marker. __set_name__ puts the method itself back.
        return cast("Callable[[S, Data], Return]", _MarkedMethod(method, _Mark(event, bus, limit)))

    return mark


def _subscribe_new_objects(owner: type) -> None:
    """Wrap ``owner.__new__``. It is used rather than ``__init__``, which ``@dataclass`` writes afterwards."""
    own_new = owner.__new__ if "__new__" in vars(owner) else None

    def __new__(cls: type, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401, N807 # It stands in for any __new__.
        create = own_new or _next_new(cls, wrapped)
        match create:
            case object.__new__ if (args or kwargs) and cls.__init__ is object.__init__:
                msg = f"{cls.__name__}() takes no arguments"
                raise TypeError(msg)
            case object.__new__:
                instance = object.__new__(cls)
            case _:
                instance = create(cls, *args, **kwargs)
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
    for mark, consumer in _marked_consumers(instance):
        try:
            mark.bus._subscribe_weakly(mark.event, consumer, mark.limit)  # noqa: SLF001 # Private to this package.
        except TypeError as error:
            msg = (
                f"{type(instance).__name__} can't be weakly referenced, which @subscribe needs. "
                "Add '__weakref__' to its __slots__, or use @dataclass(slots=True, weakref_slot=True)"
            )
            raise TypeError(msg) from error


def _marked_consumers(subscriber: object) -> list[tuple[_Mark, MethodType]]:
    """Return the marked methods of ``subscriber``, in the order its classes define them."""
    cls = type(subscriber)
    names = dict.fromkeys(name for base in reversed(cls.__mro__) for name in vars(base))
    marks = ((name, getattr(getattr_static(cls, name), _MARK, None)) for name in names)
    return [(mark, getattr(subscriber, name)) for name, mark in marks if mark is not None]
