"""Core of herogold.filtering: operators, attributes, the query tree and schemas."""

from __future__ import annotations

import operator
import types
import typing
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum
from types import MappingProxyType
from typing import TYPE_CHECKING, Annotated, Any, ClassVar, Union, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator


class QueryError(ValueError):
    """A query that the schema cannot accept."""

    def __init__(self, message: str, pos: int | None = None) -> None:
        """Keep the position of the problem next to the message."""
        super().__init__(message if pos is None else f"{message} (at position {pos})")
        self.pos = pos


# --- operators ---------------------------------------------------------------


COMPARISONS: Mapping[str, Callable[[Any, Any], Any]] = MappingProxyType(
    {
        "eq": operator.eq,
        "ne": operator.ne,
        "gt": operator.gt,
        "ge": operator.ge,
        "lt": operator.lt,
        "le": operator.le,
    },
)
"""The comparisons shared by every engine. They work on plain values and on SQLAlchemy columns alike."""


class Op(Enum):
    """A comparison. Support is read from the dunder methods of the value type."""

    EQ = ("__eq__", COMPARISONS["eq"], "=", "")
    GE = ("__ge__", COMPARISONS["ge"], ">=", ">=")
    LE = ("__le__", COMPARISONS["le"], "<=", "<=")
    GT = ("__gt__", COMPARISONS["gt"], ">", ">")
    LT = ("__lt__", COMPARISONS["lt"], "<", "<")

    def __init__(self, dunder: str, func: Callable[..., bool], symbol: str, prefix: str) -> None:
        """Store how the operator is detected, applied, shown and typed."""
        self.dunder = dunder
        self.func = func
        self.symbol = symbol  # shown in messages
        self.prefix = prefix  # what the user types in front of the value

    def supported_by(self, tp: type) -> bool:
        """Return whether `tp` can be compared with this operator."""
        if self is Op.EQ:  # every object compares for equality
            return True
        # `object` defines every dunder, so the type must override it.
        # functools.total_ordering and dataclass(order=True) both do.
        return getattr(tp, self.dunder, None) is not getattr(object, self.dunder)


# --- value types: how to turn the text of a query into a value ----------------


def _parse_bool(raw: str) -> bool:
    match raw.lower():
        case "true" | "yes" | "1":
            return True
        case "false" | "no" | "0":
            return False
        case _:
            msg = "expected true or false"
            raise ValueError(msg)


_PARSERS: Mapping[type, Callable[[str], object]] = MappingProxyType(
    {
        str: str,
        int: int,
        float: float,
        bool: _parse_bool,
        date: date.fromisoformat,
        datetime: datetime.fromisoformat,
    },
)


def parser_for(tp: object) -> Callable[[str], object] | None:
    """Return the parser for `tp`, or None when the type has none.

    Enums parse by member name, ignoring case. Other types parse through their
    most specific built-in base class. Pass `parse=` for any other type.
    """
    if isinstance(tp, type) and issubclass(tp, Enum):
        members = {m.name.lower(): m for m in tp}

        def parse_member(raw: str) -> Enum:
            member = members.get(raw.lower())
            if member is None:
                msg = f"expected one of {', '.join(members)}"
                raise ValueError(msg)
            return member

        return parse_member
    for base in getattr(tp, "__mro__", ()):  # most specific class first
        if base in _PARSERS:
            return _PARSERS[base]
    return None


def plain_type(tp: object) -> object | None:
    """Strip Annotated and Optional, so `Annotated[date, x] | None` becomes `date`.

    Returns None for a union of several types, which has no single value type.
    """
    while True:
        origin = typing.get_origin(tp)
        if origin is Annotated:
            tp = typing.get_args(tp)[0]
        elif origin in {Union, types.UnionType}:
            args = [a for a in typing.get_args(tp) if a is not type(None)]
            if len(args) != 1:
                return None
            tp = args[0]
        else:
            return tp


def split_type(tp: object) -> tuple[object | None, bool]:
    """Return the value type of `tp` and whether `tp` is a collection of it.

    `list[str]`, `Sequence[str]`, `Iterable[str]`, `set[str]` and `tuple[str, ...]` give
    `(str, True)`. Text, bytes and mappings are iterable but count as single values.
    The value type is None for a union of several types.
    """
    plain = plain_type(tp)
    origin = typing.get_origin(plain)
    if isinstance(origin, type) and issubclass(origin, Iterable) and not issubclass(origin, (str, bytes, Mapping)):
        args = typing.get_args(plain)
        if len(args) == 1 or (origin is tuple and len(args) == 2 and args[1] is Ellipsis):  # noqa: PLR2004
            return plain_type(args[0]), True
    return plain, False


# --- attributes ----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Attribute[M, T]:
    """One filterable attribute of a model class `M`, holding values of type `T`."""

    name: str
    value_type: type[T]
    getter: Callable[[M], T | None]
    parse: Callable[[str], T]
    operators: frozenset[Op]
    source: str | None = None  # the item's attribute this reads, or None for a custom getter
    doc: str = ""
    many: bool = False  # the item holds a collection of `value_type`, and a condition holds if any element matches

    @property
    def folds_case(self) -> bool:
        """Whether text comparisons ignore case (plain strings do, enums do not)."""
        return issubclass(self.value_type, str) and not issubclass(self.value_type, Enum)

    @classmethod
    def build(  # noqa: PLR0913  # keyword-only options, all optional
        cls,
        name: str,
        value_type: object,
        *,
        source: str | None = None,
        getter: Callable[[M], object] | None = None,
        parse: Callable[[str], object] | None = None,
        doc: str = "",
        many: bool = False,
    ) -> Attribute[M, object]:
        """Create an attribute, reading operators and the parser from `value_type`.

        The value is read from the item's attribute `source` (default: `name`), or by
        calling `getter(item)`. A collection type such as `list[str]` makes a multi-valued
        attribute of `str`. Pass `many=True` when a getter returns a collection.
        """
        if getter is not None and source is not None:
            msg = "pass source or getter, not both"
            raise TypeError(msg)
        plain, collection = split_type(value_type)
        if plain is None:
            msg = f"{value_type!r} is a union of several types"
            raise TypeError(msg)
        parse = parse or parser_for(plain)
        if parse is None:
            msg = f"no parser for {plain!r}; pass parse=..."
            raise TypeError(msg)
        if getter is None:
            source = source or name
            getter = operator.attrgetter(source)
        value_class = cast("type", plain)
        return cls(
            name=name,
            value_type=value_class,
            getter=getter,
            parse=parse,
            operators=frozenset(op for op in Op if op.supported_by(value_class)),
            source=source,
            doc=doc,
            many=many or collection,
        )


# --- the query tree --------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Condition:
    """One parsed use of an attribute, such as `status:open`."""

    attribute: Attribute[Any, Any]
    op: Op
    value: object


@dataclass(frozen=True, slots=True)
class SearchText:
    """Bare words: match if any search attribute contains them."""

    word: str


@dataclass(frozen=True, slots=True)
class Not:
    """The negation of one node."""

    child: Node


@dataclass(frozen=True, slots=True)
class And:
    """All children must match. No children matches everything."""

    children: tuple[Node, ...]


@dataclass(frozen=True, slots=True)
class Or:
    """Any child must match. No children matches nothing."""

    children: tuple[Node, ...]


type Node = Condition | SearchText | Not | And | Or


# --- schema: the attributes of one model class ---------------------------------


class Schema[M]:
    """All attributes available for filtering `model`."""

    def __init__(
        self,
        model: type[M],
        attributes: Iterable[Attribute[M, object]] = (),
        *,
        search: Iterable[str] = (),
    ) -> None:
        """Register `attributes`. `search` names the attributes that bare words search."""
        self.model = model
        self._attributes: dict[str, Attribute[M, object]] = {}
        self._search_names = tuple(search)
        for attribute in attributes:
            self.register(attribute)

    @classmethod
    def from_class(cls, model: type[M], *, exclude: Iterable[str] = (), search: Iterable[str] = ()) -> Schema[M]:
        """Derive one attribute per annotated attribute of `model` whose type can be parsed."""
        schema = cls(model, search=search)
        skip = set(exclude)
        for name, hint in typing.get_type_hints(model, include_extras=True).items():
            if name.startswith("_") or name in skip or typing.get_origin(hint) is ClassVar:
                continue
            plain, _ = split_type(hint)
            if plain is not None and parser_for(plain) is not None:
                schema.register(Attribute.build(name, hint))
        return schema

    def register(self, attribute: Attribute[M, object]) -> None:
        """Add an attribute. Registering a name twice raises ValueError."""
        if attribute.name in self._attributes:
            msg = f"attribute {attribute.name!r} is already registered"
            raise ValueError(msg)
        self._attributes[attribute.name] = attribute

    def attribute(
        self,
        name: str,
        value_type: object,
        *,
        parse: Callable[[str], object] | None = None,
        doc: str = "",
        many: bool = False,
    ) -> Callable[[Callable[[M], object]], Callable[[M], object]]:
        """Register a computed attribute from a function of the model (decorator)."""

        def decorator(getter: Callable[[M], object]) -> Callable[[M], object]:
            self.register(Attribute.build(name, value_type, getter=getter, parse=parse, doc=doc, many=many))
            return getter

        return decorator

    @property
    def search_attributes(self) -> tuple[Attribute[M, object], ...]:
        """The attributes that bare words in a query search."""
        return tuple(self._attributes[name] for name in self._search_names)

    def __getitem__(self, name: str) -> Attribute[M, object]:
        """Return the attribute called `name`."""
        return self._attributes[name]

    def __contains__(self, name: object) -> bool:
        """Return whether an attribute called `name` is registered."""
        return name in self._attributes

    def __iter__(self) -> Iterator[Attribute[M, object]]:
        """Iterate over the attributes in registration order."""
        return iter(self._attributes.values())

    def describe(self) -> str:
        """Return a table of the attributes, their types and their operators."""
        width = max((len(a.name) for a in self), default=0)
        lines = []
        for a in self:
            ops = " ".join(op.symbol for op in Op if op in a.operators)
            kind = f"{a.value_type.__name__}s" if a.many else a.value_type.__name__
            lines.append(f"{a.name:<{width}}  {kind:<9} {ops:<14} {a.doc}".rstrip())
        return "\n".join(lines)
