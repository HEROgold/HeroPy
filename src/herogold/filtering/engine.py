"""Compile a query tree into a function, and cache the result per query."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, Any, cast

from herogold.logic.predicate import Predicate

from .core import And, Condition, Node, Not, Op, Or, QueryError, Schema, SearchText
from .parser import parse

if TYPE_CHECKING:
    from collections.abc import Iterable


@dataclass
class Compiler[M, R](ABC):
    """Walk the query tree once. Subclasses decide what each node becomes."""

    schema: Schema[M]

    def compile(self, node: Node) -> R:
        """Compile `node` and everything below it."""
        match node:
            case Condition():
                return self.condition(node)
            case SearchText(word):
                return self.search(word)
            case Not(child):
                return self.not_(self.compile(child))
            case And(children):
                return self.and_([self.compile(c) for c in children])
            case Or(children):
                return self.or_([self.compile(c) for c in children])
        msg = f"unknown node {node!r}"
        raise TypeError(msg)

    @abstractmethod
    def condition(self, c: Condition) -> R:
        """Compile one attribute comparison."""

    @abstractmethod
    def search(self, word: str) -> R:
        """Compile bare words."""

    @abstractmethod
    def not_(self, inner: R) -> R:
        """Compile a negation."""

    @abstractmethod
    def and_(self, parts: list[R]) -> R:
        """Compile an and."""

    @abstractmethod
    def or_(self, parts: list[R]) -> R:
        """Compile an or."""


type Test[M] = Callable[[M], bool]


def _all[M](parts: list[Test[M]]) -> Test[M]:
    """Combine tests with and. Short lists get their own closure, which avoids a generator."""
    match parts:
        case []:
            return lambda _: True
        case [only]:
            return only
        case [a, b]:
            return lambda item: a(item) and b(item)
        case [a, b, c]:
            return lambda item: a(item) and b(item) and c(item)
    return lambda item: all(part(item) for part in parts)


def _any[M](parts: list[Test[M]]) -> Test[M]:
    """Combine tests with or. Short lists get their own closure, which avoids a generator."""
    match parts:
        case []:
            return lambda _: False
        case [only]:
            return only
        case [a, b]:
            return lambda item: a(item) or b(item)
        case [a, b, c]:
            return lambda item: a(item) or b(item) or c(item)
    return lambda item: any(part(item) for part in parts)


@dataclass
class PredicateCompiler[M](Compiler[M, Callable[[M], bool]]):
    """Compile a query into a plain function that tells whether one item matches.

    Each node becomes a small closure that holds its attribute reader and its value,
    so a query never goes through `eval`, `exec` or generated source. Closures
    are specialised per case (equality, ordering, case folding) so a condition
    costs one call plus one comparison. Anything that varies between queries
    is decided once, while compiling, and not again for each item.
    """

    def build(self, node: Node) -> Callable[[M], bool]:
        """Compile `node` into a function that tells whether one item matches."""
        return self.compile(node)

    def condition(self, c: Condition) -> Callable[[M], bool]:
        """Compare one attribute. A missing value (None) never matches."""
        read, compare, value = c.attribute.getter, c.op.func, c.value
        if c.attribute.many:  # holds when any element matches, so an empty collection never does
            test = self._element_test(c)

            def any_element(item: M) -> bool:
                return any(map(test, read(item) or ()))

            return any_element
        if c.attribute.folds_case:
            folded = str(value).casefold()

            def folded_test(item: M) -> bool:
                found = read(item)
                return found is not None and compare(str(found).casefold(), folded)

            return folded_test
        if c.op is Op.EQ:  # None == value is already False

            def equals(item: M) -> bool:
                return read(item) == value

            return equals

        def compared(item: M) -> bool:
            found = read(item)
            return found is not None and compare(found, value)

        return compared

    def _element_test(self, c: Condition) -> Callable[[Any], bool]:
        """Return a test of one element of a multi-valued attribute. None never matches."""
        compare, value = c.op.func, c.value
        if c.attribute.folds_case:
            folded = str(value).casefold()
            return lambda found: found is not None and compare(str(found).casefold(), folded)
        return lambda found: found is not None and compare(found, value)

    def search(self, word: str) -> Callable[[M], bool]:
        """Match when any search attribute contains `word`, ignoring case."""
        attributes = self.schema.search_attributes
        if not attributes:
            msg = f"bare word {word!r} needs a search attribute, and this schema has none"
            raise QueryError(msg)
        needle = word.casefold()

        def has(found: object) -> bool:
            return found is not None and needle in str(found).casefold()

        readers = [(a.getter, a.many) for a in attributes]

        def contains(item: M) -> bool:
            for read, many in readers:
                found = read(item)
                if any(map(has, cast("Iterable[object]", found or ()))) if many else has(found):
                    return True
            return False

        return contains

    def not_(self, inner: Callable[[M], bool]) -> Callable[[M], bool]:
        """Invert `inner`."""
        return lambda item: not inner(item)

    def and_(self, parts: list[Callable[[M], bool]]) -> Callable[[M], bool]:
        """Match when every part matches. No parts match everything."""
        return _all(parts)

    def or_(self, parts: list[Callable[[M], bool]]) -> Callable[[M], bool]:
        """Match when any part matches. No parts match nothing."""
        return _any(parts)


class Engine[M]:
    """What application code calls. Parsing and compiling are cached per query."""

    def __init__(self, schema: Schema[M], *, cache_size: int = 256) -> None:
        """Build one cache per step, each holding up to `cache_size` queries."""
        self.schema = schema

        # The inner functions use local names only, so they don't keep `self` alive.
        @lru_cache(cache_size)
        def cached_parse(query: str) -> Node:
            return parse(schema, query)

        @lru_cache(cache_size)
        def cached_predicate(query: str) -> Callable[[M], bool]:
            return PredicateCompiler(schema).build(cached_parse(query))

        self.parse: Callable[[str], Node] = cached_parse
        self._predicate = cached_predicate

    def predicate(self, query: str) -> Callable[[M], bool]:
        """Return a function that tells whether one item matches `query`."""
        return self._predicate(query)

    def apply(self, items: Iterable[M], query: str) -> list[M]:
        """Return the items that match `query`, in their original order."""
        return list(filter(self.predicate(query), items))

    def matches(self, item: M, query: str) -> Predicate[[M]]:
        """Return whether `item` matches `query`, as a `Predicate` that combines with `&`, `|` and `~`."""
        return Predicate(self.predicate(query), item)
