from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, Self, runtime_checkable

from herogold.errors import with_exception_group
from herogold.supports import SupportsDelete, SupportsGet, SupportsSet

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable


@runtime_checkable
class Filterable(Protocol):
    """An object that returns a narrowed-down copy of itself."""

    def filter(self, **kwargs: object) -> Self:
        """Return a copy restricted by ``kwargs`` (and any filters the object carries)."""
        ...


@runtime_checkable
class Sortable(Protocol):
    """An object that returns an ordered copy of itself."""

    def sort(self) -> Self:
        """Return a copy ordered by the sort criteria the object carries."""
        ...


@runtime_checkable
class Container[Owner, Value](SupportsGet[Value, Owner], SupportsSet[Value, Owner], Protocol):
    """A protocol for container types that support getting and setting items."""


class DescriptorMeta(type(Protocol)):
    """Metaclass validating Python's core descriptor definition."""

    def __instancecheck__(cls, instance: object) -> bool:
        """Check if instance is a descriptor by verifying the presence of __get__, __set__, or __delete__."""
        return isinstance(instance, (SupportsGet, SupportsSet, SupportsDelete))


class DataDescriptorMeta(type(Protocol)):
    """Metaclass validating Python's data descriptor definition.

    A data descriptor overrides __dict__ if it has __set__ OR __delete__.
    """

    def __instancecheck__(cls, instance: object) -> bool:
        """Check if data descriptor overrides __dict__ if it has __set__ OR __delete__."""
        return isinstance(instance, (SupportsSet, SupportsDelete))


class NonDataDescriptorMeta(type(Protocol)):
    """Metaclass validating Python's non-data descriptor definition."""

    def __instancecheck__(cls, instance: object) -> bool:
        """Check if non-data descriptor has __get__ without __set__ or __delete__."""
        return isinstance(instance, SupportsGet) and not isinstance(instance, (SupportsSet, SupportsDelete))


class Descriptor[Value, Owner](
    SupportsGet[Value, Owner],
    SupportsSet[Value, Owner],
    SupportsDelete,
    Protocol,
    metaclass=DescriptorMeta,
):
    """General Descriptor: Resolves if __get__, __set__, OR __delete__ are present."""


class DataDescriptor[Value, Owner](
    SupportsSet[Value, Owner],
    SupportsDelete,
    Protocol,
    metaclass=DataDescriptorMeta,
):
    """Data Descriptor: Resolves if __set__ OR __delete__ are present."""


class NonDataDescriptor[Value, Owner](
    SupportsGet[Value, Owner],
    Protocol,
    metaclass=NonDataDescriptorMeta,
):
    """Non-Data Descriptor: Resolves if __get__ is present WITHOUT __set__ or __delete__."""


class Event[**P, Return](Protocol):
    """An event protocol that allows subscribing and unsubscribing to events."""

    def subscribe(self, consumer: Callable[P, Return]) -> None:
        """Subscribe a consumer to the event."""

    def unsubscribe(self, consumer: Callable[P, Return]) -> None:
        """Unsubscribe a consumer from the event."""

    @with_exception_group
    def publish(self, *args: P.args, **kwargs: P.kwargs) -> Iterable[Return | Exception]:
        """Notify all subscribed consumers of the event."""
