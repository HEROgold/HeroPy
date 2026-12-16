"""Dispatch on the class of the first argument."""

from __future__ import annotations

import functools
from abc import get_cache_token
from functools import _find_impl, update_wrapper  # ty: ignore
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Protocol, cast

from herogold.dispatch._cache import filler

if TYPE_CHECKING:
    from collections.abc import Callable


class SingleDispatcher(Protocol):
    """The function that singledispatch returns."""

    registry: MappingProxyType[Any, Callable[..., Any]]

    def __call__(self, x: Any, /, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        """Call the implementation for the class of `x`."""
        ...

    def register(self, cls: Any, func: Callable[..., Any] | None = None) -> Any:  # noqa: ANN401
        """Register an implementation, in any form functools.singledispatch accepts."""
        ...

    def dispatch(self, cls: type) -> Callable[..., Any]:
        """Return the implementation for `cls`."""
        ...


def singledispatch(func: Callable[..., Any]) -> SingleDispatcher:  # noqa: C901, PLR0915
    """Turn `func` into a single-dispatch function, like functools.singledispatch.

    This keeps its own registry and cache, and uses the search that functools uses to pick the implementation. A
    program that uses more classes than fit in the cache goes to a functools.singledispatch with the same registry.
    """
    registry: dict[Any, Callable[..., Any]] = {object: func}
    cache: dict[type, Callable[..., Any]] = {}
    # The lookup of a functools.singledispatch, once the program has shown that it uses too many classes for the cache.
    functools_dispatch: Callable[[type], Callable[..., Any]] | None = None
    # Set once an ABC is registered. A later `SomeABC.register(cls)` changes the token and voids the cache.
    abc_token: object = None
    # Whether either of those is set, so that the usual call tests one flag.
    guarded = False

    def overflow() -> None:
        nonlocal functools_dispatch, guarded
        base = functools.singledispatch(func)
        for cls, implementation in registry.items():
            base.register(cls, implementation)
        functools_dispatch = base.dispatch
        guarded = True

    def find(cls: type) -> Callable[..., Any]:
        return registry[cls] if cls in registry else _find_impl(cls, registry)

    fill = filler(cache, find, overflow)

    def dispatch(cls: type) -> Callable[..., Any]:
        """Return the implementation for `cls`."""
        nonlocal abc_token
        if functools_dispatch is not None:
            return functools_dispatch(cls)
        if abc_token is not None and abc_token != (current := get_cache_token()):
            cache.clear()
            abc_token = current
        return cache[cls] if cls in cache else fill(cls)

    def wrapper(x: Any, /, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        # Repeats what `dispatch` does, because calling it would add a third to the time of a call.
        nonlocal abc_token
        if guarded:
            if functools_dispatch is not None:
                return functools_dispatch(x.__class__)(x, *args, **kwargs)
            if abc_token != (current := get_cache_token()):
                cache.clear()
                abc_token = current
        # `x.__class__` and not `type(x)`, so that proxies dispatch as the class they report.
        try:
            implementation = cache[x.__class__]
        except KeyError:
            implementation = fill(x.__class__)
        return implementation(x, *args, **kwargs)

    def register(cls: Any, func: Callable[..., Any] | None = None) -> Any:  # noqa: ANN401
        nonlocal abc_token
        if isinstance(cls, type):
            if func is None:
                return lambda implementation: register(cls, implementation)
            result = registry[cls] = func
            added: Any = (cls,)
        else:
            # A union or an annotated function. functools validates it and says which classes it stands for.
            probe = functools.singledispatch(lambda: None)
            result = probe.register(cls, func)
            if func is None and result is not cls:
                return lambda implementation: register(cls, implementation)
            added = [found for found, implementation in probe.registry.items() if implementation is result]
            registry.update(dict.fromkeys(added, result))
        if abc_token is None and any(hasattr(new, "__abstractmethods__") for new in added):
            abc_token = get_cache_token()
        clear_cache()
        return result

    def clear_cache() -> None:
        nonlocal functools_dispatch, guarded
        functools_dispatch = None
        guarded = abc_token is not None
        cache.clear()

    update_wrapper(wrapper, func)
    wrapper.__dict__.update(register=register, dispatch=dispatch, registry=MappingProxyType(registry), _clear_cache=clear_cache)
    return cast("SingleDispatcher", wrapper)
