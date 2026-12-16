"""Type hints as patterns that can be compared with each other and checked against values."""

from __future__ import annotations

from abc import ABCMeta
from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import dataclass
from inspect import Parameter, signature
from itertools import product
from types import NoneType, UnionType
from typing import Any, Union, get_args, get_origin, get_type_hints

POSITIONAL = (Parameter.POSITIONAL_ONLY, Parameter.POSITIONAL_OR_KEYWORD)
MAPPING_ARGS = 2

type Check = Callable[[Any], bool]
type Signature = tuple[TypePattern, ...]


@dataclass(frozen=True, slots=True)
class TypePattern:
    """One parameter of a rule: a class, or a collection such as `list[int]`."""

    origin: type
    args: tuple[tuple[TypePattern, ...], ...] = ()
    """The alternatives for each type argument. `dict[str, int | None]` has 1 for the key and 2 for the value."""
    variadic: bool = False
    """Whether this is `tuple[X, ...]`."""

    def classes(self) -> Iterator[type]:
        """Yield every class in this pattern."""
        yield self.origin
        for options in self.args:
            for option in options:
                yield from option.classes()

    def contents_checker(self) -> Check:
        """Build a function that checks the contents of a value whose class is already known to match `origin`.

        It looks at a collection's first element only, whatever the size. A fixed-size tuple is checked completely.
        """
        accepted: Any = [_accepted(options) for options in self.args]
        if issubclass(self.origin, tuple) and not self.variadic:
            count = len(accepted)
            return lambda value: len(value) == count and all(map(isinstance, value, accepted))
        if issubclass(self.origin, Mapping):
            accepted_key, accepted_value = accepted

            def check_mapping(value: Any) -> bool:  # noqa: ANN401
                for key in value:
                    return isinstance(key, accepted_key) and isinstance(value[key], accepted_value)
                return True

            return check_mapping
        (accepted_item,) = accepted

        def check_collection(value: Any) -> bool:  # noqa: ANN401
            for item in value:
                return isinstance(item, accepted_item)
            return True

        return check_collection

    def decided_by_element(self) -> bool:
        """Check whether the class of the first element decides if a collection matches, as for `list[int]`."""
        if len(self.args) != 1 or (issubclass(self.origin, tuple) and not self.variadic):
            return False
        return all(
            not option.args and type(option.origin).__instancecheck__ in (type.__instancecheck__, ABCMeta.__instancecheck__)
            for option in self.args[0]
        )

    def narrows(self, other: TypePattern) -> bool:
        """Check whether everything this accepts is also accepted by `other`."""
        if not issubclass(self.origin, other.origin):
            return False
        if not other.args:
            return True
        if other.variadic or (issubclass(self.origin, tuple) and not issubclass(other.origin, tuple)):
            others = other.args * len(self.args)
        elif len(self.args) != len(other.args) or (self.variadic and issubclass(other.origin, tuple)):
            return False
        else:
            others = other.args
        return bool(self.args) and all(
            all(any(option.narrows(wider) for wider in wide) for option in options)
            for options, wide in zip(self.args, others, strict=True)
        )


class _NestedPattern:
    """A collection inside another one, in a form that isinstance accepts next to classes."""

    def __init__(self, pattern: TypePattern) -> None:
        self._origin = pattern.origin
        self._check = pattern.contents_checker()

    def __instancecheck__(self, value: object) -> bool:
        return isinstance(value, self._origin) and self._check(value)


def annotated_signatures(fn: Callable[..., Any]) -> list[Signature]:
    """Read the signatures from annotations. Each parameter with a default adds a signature that includes it."""
    hints = get_type_hints(fn)
    parameters = [p for p in signature(fn).parameters.values() if p.kind in POSITIONAL]
    if not any(p.name in hints for p in parameters):
        msg = f"{fn!r} has no annotated positional parameters. Annotate them or use register(*types)."
        raise TypeError(msg)
    required = max(1, sum(p.default is Parameter.empty for p in parameters))
    options = [parse_hint(hints.get(p.name, object)) for p in parameters]
    return [found for count in range(required, len(options) + 1) for found in product(*options[:count])]


def parse_hint(hint: Any) -> tuple[TypePattern, ...]:  # noqa: ANN401
    """Turn a type hint into patterns, one for each member of a union."""
    if hint is Any:
        return (TypePattern(object),)
    if hint is None:
        return (TypePattern(NoneType),)
    if isinstance(hint, type):
        return (TypePattern(hint),)
    origin, args = get_origin(hint), get_args(hint)
    if origin in (Union, UnionType):
        return tuple(pattern for member in args for pattern in parse_hint(member))
    if isinstance(origin, type) and args:
        variadic = origin is tuple and args[-1] is Ellipsis
        options = tuple(parse_hint(arg) for arg in (args[:1] if variadic else args))
        expected = MAPPING_ARGS if issubclass(origin, Mapping) else 1
        if origin is tuple or (issubclass(origin, Collection) and len(args) == expected):
            return (TypePattern(origin, options, variadic),)
    msg = f"Cannot dispatch on {hint!r}. Use a class, a union, or a collection such as list[int]."
    raise TypeError(msg)


def _accepted(options: tuple[TypePattern, ...]) -> Any:  # noqa: ANN401
    """Return what to give isinstance as its second argument to check a value against several alternatives."""
    found = tuple([_NestedPattern(option) if option.args else option.origin for option in options])
    return found[0] if len(found) == 1 else found
