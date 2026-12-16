"""The rules of a multiple dispatcher, and the search for the one that fits a call."""

from __future__ import annotations

from abc import get_cache_token
from functools import partial
from itertools import product
from typing import TYPE_CHECKING, Any, get_origin

from herogold.dispatch._cache import MAX_CACHED
from herogold.dispatch._patterns import TypePattern, annotated_signatures, parse_hint

if TYPE_CHECKING:
    from collections.abc import Callable

    from herogold.dispatch._patterns import Signature

type Classes = tuple[type, ...]


class Rules:
    """The rules of one dispatcher.

    A plain rule is made of classes only. A value rule has a collection such as `list[int]`, so whether it matches
    also depends on the value of the argument.
    """

    def __init__(self, default: Callable[..., Any] | None) -> None:
        """Use `default` when no rule matches. Without one, such a call raises a TypeError."""
        self._default = default
        self._plain: dict[Classes, Callable[..., Any]] = {}
        # The plain rules by their first class, so that a search skips the unrelated ones.
        self._by_first: dict[type, list[Classes]] = {}
        # The plain rules whose first class customizes issubclass, as ABCs do. Every search has to try them.
        self._unindexed: list[Classes] = []
        self._valued: dict[Signature, Callable[..., Any]] = {}
        # Set once an ABC is registered. A later `SomeABC.register(cls)` changes the token and voids the caches.
        self.abc_token: object = None
        self.cache: dict[Classes, Callable[..., Any]] = {}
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
            return partial(self._add_plain, types)
        first = types[0]
        if len(types) == 1 and callable(first) and not isinstance(first, type) and get_origin(first) is None:
            return self._add(annotated_signatures(first), first)
        return partial(self._add, list(product(*map(parse_hint, types))))

    def find(self, classes: Classes) -> Callable[..., Any]:
        """Find the implementation for a call with arguments of these classes."""
        if self._valued:
            valued = [
                found
                for found in self._valued
                if len(found) <= len(classes) and all(issubclass(cls, p.origin) for cls, p in zip(classes, found, strict=False))
            ]
            if valued:
                return self._value_dispatcher(valued, classes)
        # A rule for exactly these classes is the most specific one.
        return self._plain[classes] if classes in self._plain else self._most_specific(classes)

    def _add[F: Callable[..., Any]](self, signatures: list[Signature], fn: F) -> F:
        """Register an implementation for each signature."""
        for found in signatures:
            if any(pattern.args for pattern in found):
                self._valued[found] = fn
                self._watch_abcs([cls for pattern in found for cls in pattern.classes()])
            else:
                self._add_plain(tuple([pattern.origin for pattern in found]), fn)
        self.clear()
        return fn

    def _add_plain[F: Callable[..., Any]](self, classes: Classes, fn: F) -> F:
        """Register an implementation for plain classes."""
        if classes not in self._plain:
            first = classes[0]
            if type(first) is type or type(first).__subclasscheck__ is type.__subclasscheck__:
                self._by_first.setdefault(first, []).append(classes)
            else:
                self._unindexed.append(classes)
        self._plain[classes] = fn
        self._watch_abcs(classes)
        self.clear()
        return fn

    def _watch_abcs(self, classes: Classes | list[type]) -> None:
        """Start to watch for virtual subclasses if there is an ABC in `classes`."""
        for cls in classes:
            if type(cls) is not type and hasattr(cls, "__abstractmethods__"):
                self.abc_token = get_cache_token()

    def _matching(self, classes: Classes) -> list[Classes]:
        """Return the plain rules that match arguments of these classes."""
        by_first = self._by_first
        bases = classes[0].__mro__ if classes else ()
        candidates = [rule for base in bases if base in by_first for rule in by_first[base]]
        if self._unindexed:
            candidates += self._unindexed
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
        return matches

    def _most_specific(self, classes: Classes) -> Callable[..., Any]:
        """Return the implementation of the plain rule that is at least as specific as every other match."""
        matches = self._matching(classes)
        if not matches:
            return self._fallback(classes)
        best = matches[0]
        if len(matches) > 1:
            for rule in matches:
                if _narrows(rule, best):
                    best = rule
            if not all(_narrows(best, rule) for rule in matches):
                raise _ambiguous(classes)
        return self._plain[best]

    def _fallback(self, classes: Classes) -> Callable[..., Any]:
        if self._default is None:
            msg = f"No matching dispatch for ({_names(classes)})"
            raise TypeError(msg)
        return self._default

    def _value_dispatcher(self, valued: list[Signature], classes: Classes) -> Callable[..., Any]:
        """Build a function that looks at the argument values to pick between `valued` and the matching plain rules.

        It tries the most specific rule first. Once one matches, only its rivals still need a check: the later rules
        that aren't strictly wider. A rival that matches too makes the call ambiguous.
        """
        implementations = {found: self._valued[found] for found in valued}
        for rule in self._matching(classes):
            implementations[tuple([TypePattern(cls) for cls in rule])] = self._plain[rule]
        ordered = list(implementations)
        if len(ordered) > 1:
            ordered.sort(key=lambda rule: sum(_signature_narrows(rule, other) for other in implementations), reverse=True)
        checks = [[(index, p.contents_checker()) for index, p in enumerate(rule) if p.args] for rule in ordered]
        steps = [
            (
                checks[index],
                implementations[rule],
                [
                    checks[later]
                    for later in range(index + 1, len(ordered))
                    if not _signature_narrows(rule, ordered[later]) or _signature_narrows(ordered[later], rule)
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

        nested = [(index, pattern) for found in valued for index, pattern in enumerate(found) if pattern.args]
        positions = {index for index, _ in nested}
        if len(positions) == 1 and all(pattern.decided_by_element() for _, pattern in nested):
            return _element_dispatcher(pick, positions.pop())
        return lambda *args, **kwargs: pick(args)(*args, **kwargs)


def _ambiguous(classes: Classes) -> TypeError:
    return TypeError(f"Ambiguous dispatch for ({_names(classes)}): several rules match and none is the most specific")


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


def _names(classes: Classes) -> str:
    return ", ".join(cls.__qualname__ for cls in classes)


def _narrows(rule: Classes, other: Classes) -> bool:
    """Check whether a plain rule is at least as specific as `other` in every position."""
    return len(rule) >= len(other) and all(map(issubclass, rule, other))


def _signature_narrows(rule: Signature, other: Signature) -> bool:
    """Check whether a rule is at least as specific as `other` in every position."""
    return len(rule) >= len(other) and all(map(TypePattern.narrows, rule, other))
