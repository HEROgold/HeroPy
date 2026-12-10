"""The two ways to make a class filterable: `@filterable` with markers, or `@filterable_all`."""

from __future__ import annotations

import types
import typing
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar, cast

from .core import Attribute, Schema, parser_for, split_type
from .engine import Engine

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

_ENGINE_ATTR = "__filtering_engine__"


@dataclass(frozen=True, slots=True)
class Filterable:
    """Marks one attribute as filterable: `Annotated[int, Filterable]`, or with options."""

    name: str | None = None  # the key in a query, if different from the attribute name
    doc: str = ""
    search: bool = False  # bare words in a query search this attribute
    parse: Callable[[str], object] | None = None  # needed for types without a built-in parser


def _marker(hint: object) -> Filterable | None:
    """Find the Filterable marker inside an annotation, looking through Optional."""
    match typing.get_origin(hint):
        case typing.Annotated:
            base, *metadata = typing.get_args(hint)
            for item in metadata:
                match item:
                    case Filterable():
                        return item
                    case _ if item is Filterable:  # used bare
                        return Filterable()
            return _marker(base)
        case typing.Union | types.UnionType:
            args = [a for a in typing.get_args(hint) if a is not type(None)]
            return _marker(args[0]) if len(args) == 1 else None
    return None


def _attributes(cls: type) -> Iterator[tuple[str, object, Filterable | None]]:
    for attr, hint in typing.get_type_hints(cls, include_extras=True).items():
        if not attr.startswith("_") and typing.get_origin(hint) is not ClassVar:
            yield attr, hint, _marker(hint)


def _install[C: type](cls: C, schema: Schema[object]) -> C:
    if _ENGINE_ATTR in vars(cls):
        msg = f"{cls.__name__} is already filterable"
        raise TypeError(msg)
    setattr(cls, _ENGINE_ATTR, Engine(schema))
    return cls


def filters_for[M](cls: type[M]) -> Engine[M]:
    """Return the engine of a class made filterable with a decorator in this module."""
    engine = vars(cls).get(_ENGINE_ATTR)  # only the class itself, never a base class
    if engine is None:
        msg = f"{cls.__name__} is not filterable"
        raise TypeError(msg)
    return cast("Engine[M]", engine)


def filterable[C: type](cls: C) -> C:
    """Make a class filterable by its attributes marked `Annotated[T, Filterable]`."""
    attributes: list[Attribute[object, object]] = []
    search: list[str] = []
    for attr, hint, marker in _attributes(cls):
        if marker is None:
            continue
        plain, _ = split_type(hint)
        if plain is None:
            msg = f"{cls.__name__}.{attr}: a union of several types has no single value type"
            raise TypeError(msg)
        if marker.parse is None and parser_for(plain) is None:
            msg = f"{cls.__name__}.{attr}: no parser for {plain!r}. Pass Filterable(parse=...)."
            raise TypeError(msg)
        attribute = Attribute.build(marker.name or attr, hint, source=attr, parse=marker.parse, doc=marker.doc)
        attributes.append(attribute)
        if marker.search:
            search.append(attribute.name)
    if not attributes:
        msg = f"{cls.__name__} has no Annotated[..., Filterable] attributes. Mark some, or use @filterable_all."
        raise TypeError(msg)
    return _install(cls, Schema(cls, attributes, search=search))


def filterable_all[C: type](cls: C) -> C:
    """Make a class filterable by every attribute whose type can be parsed, with defaults only."""
    marked = [attr for attr, _, marker in _attributes(cls) if marker is not None]
    if marked:
        msg = (
            f"{cls.__name__}: @filterable_all can't be combined with Filterable markers "
            f"({', '.join(marked)}). Remove the markers, or use @filterable."
        )
        raise TypeError(msg)
    return _install(cls, Schema.from_class(cls))
