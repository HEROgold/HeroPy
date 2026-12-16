"""Dispatch on the classes of several arguments."""

from __future__ import annotations

from abc import ABCMeta, get_cache_token
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from functools import partial, update_wrapper
from inspect import Parameter, signature
from itertools import product
from types import NoneType, UnionType
from typing import Any, Protocol, Union, cast, get_args, get_origin, get_type_hints

from herogold.dispatch._cache import MAX_CACHED, filler

POSITIONAL = (Parameter.POSITIONAL_ONLY, Parameter.POSITIONAL_OR_KEYWORD)
MAPPING_ARGS = 2


@dataclass(frozen=True, slots=True)
class TypePattern:
    """One parameter of a rule: a class, or a collection such as `list[int]`."""

    origin: type
    args: tuple[tuple[TypePattern, ...], ...] = ()
    """The alternatives for each type argument. `dict[str, int | None]` has 1 for the key and 2 for the value."""
    variadic: bool = False
    """Whether this is `tuple[X, ...]`."""

    def checker(self) -> Check:
        """Build a function that checks a value. It looks at a collection's first element only, whatever the size."""
        origin = self.origin
        items = [_any_checker(options) for options in self.args]
        if not items:
            return lambda value: isinstance(value, origin)
        if issubclass(origin, tuple) and not self.variadic:
            return lambda value: (
                isinstance(value, origin)
                and len(value) == len(items)
                and all(check(item) for check, item in zip(items, value, strict=True))
            )
        if issubclass(origin, Mapping):
            check_key, check_value = items

            def check_mapping(value: Any) -> bool:  # noqa: ANN401
                if not isinstance(value, origin):
                    return False
                if not value:
                    return True
                key, item = next(iter(value.items()))
                return check_key(key) and check_value(item)

            return check_mapping
        check = items[0]
        return lambda value: isinstance(value, origin) and (not value or check(next(iter(value))))

    def contents_checker(self) -> Check:
        """Build a function that checks the contents of a value whose class is already known to match."""
        if any(option.args for options in self.args for option in options):
            return self.checker()
        plain: Any = [
            options[0].origin if len(options) == 1 else tuple(option.origin for option in options) for options in self.args
        ]
        if issubclass(self.origin, tuple) and not self.variadic:
            count = len(plain)
            return lambda value: len(value) == count and all(map(isinstance, value, plain))
        if issubclass(self.origin, Mapping):
            plain_key, plain_value = plain

            def check_mapping(value: Any) -> bool:  # noqa: ANN401
                for key in value:
                    return isinstance(key, plain_key) and isinstance(value[key], plain_value)
                return True

            return check_mapping
        (plain_item,) = plain

        def check_collection(value: Any) -> bool:  # noqa: ANN401
            for item in value:
                return isinstance(item, plain_item)
            return True

        return check_collection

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


type Check = Callable[[Any], bool]
type Signature = tuple[TypePattern, ...]


@dataclass(frozen=True, slots=True)
class Rule:
    """A registered implementation and the signature it was registered for."""

    signature: Signature
    origins: tuple[type, ...]
    implementation: Callable[..., Any]

    def narrows(self, other: Rule) -> bool:
        """Check whether this rule is at least as specific as `other` in every position."""
        return len(self.signature) >= len(other.signature) and all(
            mine.narrows(theirs) for mine, theirs in zip(self.signature, other.signature, strict=False)
        )

    def value_checks(self) -> list[tuple[int, Check]]:
        """Return the argument positions that need their value checked, such as `list[int]`, with the check for each."""
        return [(index, pattern.contents_checker()) for index, pattern in enumerate(self.signature) if pattern.args]


class _Rules:
    """The rules of one dispatcher, and the search for the one that fits a call."""

    def __init__(self, default: Callable[..., Any] | None) -> None:
        self.default = default
        # Rules of plain classes, by those classes.
        self._exact: dict[tuple[type, ...], Callable[..., Any]] = {}
        # The same rules by their first class, so that a search skips the unrelated ones.
        self._by_first: dict[type, list[tuple[type, ...]]] = {}
        # The same rules as far as they aren't in `_rules` yet. Only a dispatcher with value rules needs them there.
        self._pending: dict[tuple[type, ...], Callable[..., Any]] = {}
        self._rules: dict[Signature, Rule] = {}
        # Whether a rule such as list[int] exists, which depends on the value.
        self._has_value_rules = False
        # Whether no registered class customizes issubclass, as ABCs do. Then a class's bases say everything.
        self._bases_decide = True
        # Set once an ABC is registered. A later `SomeABC.register(cls)` changes the token and voids the caches.
        self.abc_token: object = None
        self.cache: dict[tuple[type, ...], Callable[..., Any]] = {}
        # For calls with one argument, by the class itself, which saves building a tuple.
        self.single: dict[type, Callable[..., Any]] = {}

    def clear(self) -> None:
        """Forget which implementation was found for which classes."""
        self.cache.clear()
        self.single.clear()

    def register(self, *types: Any) -> Any:  # noqa: ANN401
        """Register an implementation, as `@f.register(int, str)` or as `@f.register` on an annotated function."""
        if not types:
            msg = "register() needs at least one type"
            raise TypeError(msg)
        # typing.Any is a class too, but it means `object` here.
        if all([isinstance(cls, type) and cls is not Any for cls in types]):  # noqa: C419 - faster than a generator
            return partial(self._add_classes, types)
        first = types[0]
        if len(types) == 1 and callable(first) and not isinstance(first, type) and get_origin(first) is None:
            return self._add(_annotated_signatures(first), first)
        return partial(self._add, list(product(*map(_patterns, types))))

    def find(self, classes: tuple[type, ...]) -> Callable[..., Any]:
        """Find the implementation for a call with arguments of these classes."""
        if not self._has_value_rules:
            # A rule for exactly these classes is the most specific one.
            return self._exact[classes] if classes in self._exact else self._find_plain(classes)
        for plain, fn in self._pending.items():
            found = tuple([TypePattern(cls) for cls in plain])
            self._rules[found] = Rule(found, plain, fn)
        self._pending.clear()
        rules = [
            rule
            for rule in self._rules.values()
            if len(rule.origins) <= len(classes) and all(map(issubclass, classes, rule.origins))
        ]
        if any(pattern.args for rule in rules for pattern in rule.signature):
            # A rule such as list[int] depends on the value, so the class alone can't decide it.
            return self._value_dispatcher(rules, classes)
        return self._most_specific([rule.origins for rule in rules], classes)

    def find_single(self, cls: type) -> Callable[..., Any]:
        """Find the implementation for a call with one argument."""
        return self.find((cls,))

    def _add_classes[F: Callable[..., Any]](self, classes: tuple[type, ...], fn: F) -> F:
        """Register an implementation for plain classes."""
        if classes not in self._exact:
            self._by_first.setdefault(classes[0], []).append(classes)
        self._exact[classes] = self._pending[classes] = fn
        for cls in classes:
            if type(cls) is not type:
                if type(cls).__subclasscheck__ is not type.__subclasscheck__:
                    self._bases_decide = False
                if hasattr(cls, "__abstractmethods__"):
                    self.abc_token = get_cache_token()
        self.clear()
        return fn

    def _add[F: Callable[..., Any]](self, signatures: list[Signature], fn: F) -> F:
        for found in signatures:
            origins = tuple([pattern.origin for pattern in found])
            nested = [option.origin for pattern in found for options in pattern.args for option in options]
            if not nested:
                self._add_classes(origins, fn)
                continue
            self._has_value_rules = True
            self._rules[found] = Rule(found, origins, fn)
            if any(hasattr(origin, "__abstractmethods__") for origin in (*origins, *nested)):
                self.abc_token = get_cache_token()
        self.clear()
        return fn

    def _find_plain(self, classes: tuple[type, ...]) -> Callable[..., Any]:
        """Find the most specific rule when all rules are made of plain classes."""
        candidates: Any = self._exact
        if self._bases_decide:
            by_first = self._by_first
            bases = classes[0].__mro__ if classes else ()
            candidates = [rule for base in bases if base in by_first for rule in by_first[base]]
        count = len(classes)
        matches = []
        for rule in candidates:
            if len(rule) > count:
                continue
            # A plain loop, because this runs for every candidate on the first call with new classes.
            for cls, origin in zip(classes, rule, strict=False):
                if not issubclass(cls, origin):
                    break
            else:
                matches.append(rule)
        return self._most_specific(matches, classes)

    def _most_specific(self, matches: list[tuple[type, ...]], classes: tuple[type, ...]) -> Callable[..., Any]:
        """Return the implementation of the match that is at least as specific as every other one."""
        if not matches:
            return self._fallback(classes)
        best = matches[0]
        for rule in matches:
            if rule is not best and _narrows(rule, best):
                best = rule
        if not all(rule is best or _narrows(best, rule) for rule in matches):
            raise _ambiguous(classes)
        return self._exact[best]

    def _fallback(self, classes: tuple[type, ...]) -> Callable[..., Any]:
        if self.default is None:
            msg = f"No matching dispatch for ({_names(classes)})"
            raise TypeError(msg)
        return self.default

    def _value_dispatcher(self, rules: list[Rule], classes: tuple[type, ...]) -> Callable[..., Any]:
        """Build a function that picks between `rules` by looking at the argument values.

        It tries the most specific rule first. Once one matches, only its rivals still need a check: the later rules
        that aren't strictly wider. A rival that matches too makes the call ambiguous.
        """
        ordered = sorted(rules, key=lambda rule: sum(rule.narrows(other) for other in rules), reverse=True)
        checks = [rule.value_checks() for rule in ordered]
        steps = [
            (
                checks[index],
                rule.implementation,
                [
                    checks[later]
                    for later in range(index + 1, len(ordered))
                    if not rule.narrows(ordered[later]) or ordered[later].narrows(rule)
                ],
            )
            for index, rule in enumerate(ordered)
        ]

        def pick(args: tuple[Any, ...]) -> Callable[..., Any]:
            for needed, implementation, rivals in steps:
                for index, check in needed:
                    if not check(args[index]):
                        break
                else:
                    for rival in rivals:
                        if all(check(args[index]) for index, check in rival):
                            raise _ambiguous(classes)
                    return implementation
            return self._fallback(classes)

        nested = [(index, pattern) for rule in rules for index, pattern in enumerate(rule.signature) if pattern.args]
        positions = {index for index, _ in nested}
        if len(positions) == 1 and all(_decided_by_element(pattern) for _, pattern in nested):
            return _element_dispatcher(pick, positions.pop())
        return lambda *args, **kwargs: pick(args)(*args, **kwargs)


class MultiDispatcher(Protocol):
    """The function that fast_multidispatch returns."""

    def __call__(self, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        """Call the implementation for the classes of the arguments."""
        ...

    def register(self, *types: Any) -> Any:  # noqa: ANN401
        """Register an implementation, as `@f.register(int, str)` or as `@f.register` on an annotated function."""
        ...


def fast_multidispatch(default: Callable[..., Any] | None = None) -> MultiDispatcher:  # noqa: C901
    """Build a function that picks its implementation from the classes of its positional arguments.

    The most specific rule wins, whatever the registration order. Two equally specific rules raise a TypeError.
    A rule looks at the leading arguments, and the implementation receives any others unchanged. When no rule matches
    it calls `default`. Without one, such a call raises a TypeError.

    The result is a plain function and not an instance with `__call__`, because CPython calls functions faster.
    """
    rules = _Rules(default)
    cache, single = rules.cache, rules.single
    fill, fill_single = filler(cache, rules.find), filler(single, rules.find_single)
    bind = _binder(default)

    def wrapper(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        if rules.abc_token is not None and rules.abc_token != (current := get_cache_token()):
            rules.clear()
            rules.abc_token = current
        if kwargs:
            args = bind(args, kwargs)
            classes = tuple([arg.__class__ for arg in args])
        else:
            # The common argument counts come first, because building the key in a loop takes longer.
            count = len(args)
            if count == 2:  # noqa: PLR2004
                a, b = args
                try:
                    implementation = cache[a.__class__, b.__class__]
                except KeyError:
                    implementation = fill((a.__class__, b.__class__))
                return implementation(a, b)
            if count == 1:
                (a,) = args
                try:
                    implementation = single[a.__class__]
                except KeyError:
                    implementation = fill_single(a.__class__)
                return implementation(a)
            if count == 3:  # noqa: PLR2004
                a, b, c = args
                classes = (a.__class__, b.__class__, c.__class__)
            else:
                classes = tuple([arg.__class__ for arg in args])
        try:
            implementation = cache[classes]
        except KeyError:
            implementation = fill(classes)
        return implementation(*args, **kwargs)

    if default is not None:
        update_wrapper(wrapper, default)
    wrapper.__dict__["register"] = rules.register
    return cast("MultiDispatcher", wrapper)


def _any_checker(options: tuple[TypePattern, ...]) -> Check:
    """Build a function that checks a value against several alternatives."""
    plain = tuple(option.origin for option in options if not option.args)
    nested = [option.checker() for option in options if option.args]
    if not nested:
        return lambda value: isinstance(value, plain)
    return lambda value: isinstance(value, plain) or any(check(value) for check in nested)


def _patterns(hint: Any) -> tuple[TypePattern, ...]:  # noqa: ANN401
    """Turn a type hint into patterns, one for each member of a union."""
    if hint is Any:
        return (TypePattern(object),)
    if hint is None:
        return (TypePattern(NoneType),)
    if isinstance(hint, type):
        return (TypePattern(hint),)
    origin, args = get_origin(hint), get_args(hint)
    if origin in (Union, UnionType):
        return tuple(pattern for member in args for pattern in _patterns(member))
    if isinstance(origin, type) and args:
        variadic = origin is tuple and args[-1] is Ellipsis
        options = tuple(_patterns(arg) for arg in (args[:1] if variadic else args))
        expected = MAPPING_ARGS if issubclass(origin, Mapping) else 1
        if origin is tuple or (issubclass(origin, Collection) and len(args) == expected):
            return (TypePattern(origin, options, variadic),)
    msg = f"Cannot dispatch on {hint!r}. Use a class, a union, or a collection such as list[int]."
    raise TypeError(msg)


def _annotated_signatures(fn: Callable[..., Any]) -> list[Signature]:
    """Read the signatures from annotations. Each parameter with a default adds a signature that includes it."""
    hints = get_type_hints(fn)
    parameters = [p for p in signature(fn).parameters.values() if p.kind in POSITIONAL]
    if not any(p.name in hints for p in parameters):
        msg = f"{fn!r} has no annotated positional parameters. Annotate them or use register(*types)."
        raise TypeError(msg)
    required = max(1, sum(p.default is Parameter.empty for p in parameters))
    options = [_patterns(hints.get(p.name, object)) for p in parameters]
    return [found for count in range(required, len(options) + 1) for found in product(*options[:count])]


def _decided_by_element(pattern: TypePattern) -> bool:
    """Check whether the class of a collection's first element decides if the collection matches, as for `list[int]`."""
    if len(pattern.args) != 1 or (issubclass(pattern.origin, tuple) and not pattern.variadic):
        return False
    return all(
        not option.args and type(option.origin).__instancecheck__ in (type.__instancecheck__, ABCMeta.__instancecheck__)
        for option in pattern.args[0]
    )


def _narrows(rule: tuple[type, ...], other: tuple[type, ...]) -> bool:
    """Check whether `rule` is at least as specific as `other` in every position."""
    return len(rule) >= len(other) and all(map(issubclass, rule, other))


def _element_dispatcher(pick: Callable[[tuple[Any, ...]], Callable[..., Any]], position: int) -> Callable[..., Any]:
    """Build a function that remembers what `pick` returns for each class of first element in the argument."""
    chosen: dict[tuple[type, type] | None, Callable[..., Any]] = {}

    def dispatch(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        key = None
        for item in args[position]:
            # Both the real class and the one a proxy reports, because isinstance accepts either.
            key = (type(item), item.__class__)
            break
        implementation = chosen.get(key)
        if implementation is None:
            implementation = pick(args)
            if len(chosen) >= MAX_CACHED:
                chosen.clear()
            chosen[key] = implementation
        return implementation(*args, **kwargs)

    return dispatch


def _binder(default: Callable[..., Any] | None) -> Callable[[tuple[Any, ...], dict[str, Any]], tuple[Any, ...]]:
    """Build a function that moves keywords naming a positional parameter of `default` into the positional arguments."""
    # Read on the first call with keywords, because inspect.signature is most of the cost of creating a dispatcher.
    names: list[str | None] | None = None

    def bind(args: tuple[Any, ...], kwargs: dict[str, Any]) -> tuple[Any, ...]:
        nonlocal names
        if names is None:
            parameters = signature(default).parameters.values() if default is not None else ()
            names = [p.name if p.kind is Parameter.POSITIONAL_OR_KEYWORD else None for p in parameters if p.kind in POSITIONAL]
        moved = []
        for name in names[len(args) :]:
            if name is None or name not in kwargs:
                break
            moved.append(kwargs.pop(name))
        return (*args, *moved)

    return bind


def _names(classes: tuple[type, ...]) -> str:
    return ", ".join(cls.__qualname__ for cls in classes)


def _ambiguous(classes: tuple[type, ...]) -> TypeError:
    return TypeError(f"Ambiguous dispatch for ({_names(classes)}): several rules match and none is the most specific")
