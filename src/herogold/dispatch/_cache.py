"""The bounded cache that both dispatchers use."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

MAX_CACHED = 4096


def filler[K](
    cache: dict[K, Callable[..., Any]],
    find: Callable[[K], Callable[..., Any]],
    on_overflow: Callable[[], None] | None = None,
) -> Callable[[K], Callable[..., Any]]:
    """Return a function that finds the implementation for a key and stores it in `cache`.

    The cache holds strong references to classes, so it stops growing at MAX_CACHED entries. While it is full, other
    keys are found again on every lookup. After MAX_CACHED of those lookups the cache empties itself, which makes
    room for the keys that are in use now, and `on_overflow` is called.

    `cache` is an exact dict and not a subclass with `__missing__`, because CPython only specializes subscripting for
    exact dicts.
    """
    uncached = 0

    def fill(key: K) -> Callable[..., Any]:
        nonlocal uncached
        implementation = find(key)
        if len(cache) < MAX_CACHED:
            cache[key] = implementation
            return implementation
        uncached += 1
        if uncached >= MAX_CACHED:
            uncached = 0
            cache.clear()
            if on_overflow is not None:
                on_overflow()
        return implementation

    return fill
