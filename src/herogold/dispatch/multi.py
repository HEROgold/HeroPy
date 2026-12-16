"""Dispatch on the classes of several arguments."""

from __future__ import annotations

from abc import get_cache_token
from functools import update_wrapper
from inspect import Parameter, signature
from typing import TYPE_CHECKING, Any, Protocol, cast

from herogold.dispatch._cache import filler
from herogold.dispatch._patterns import POSITIONAL
from herogold.dispatch._rules import Rules

if TYPE_CHECKING:
    from collections.abc import Callable


class MultiDispatcher(Protocol):
    """The function that multidispatch returns."""

    def __call__(self, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        """Call the implementation for the classes of the arguments."""
        ...

    def register(self, *types: Any) -> Any:  # noqa: ANN401
        """Register an implementation, as `@f.register(int, str)` or as `@f.register` on an annotated function."""
        ...


def multidispatch(default: Callable[..., Any] | None = None) -> MultiDispatcher:  # noqa: C901
    """Build a function that picks its implementation from the classes of its positional arguments.

    The most specific rule wins, whatever the registration order. Two equally specific rules raise a TypeError.
    A rule looks at the leading arguments, and the implementation receives any others unchanged. When no rule matches
    it calls `default`. Without one, such a call raises a TypeError.

    The result is a plain function and not an instance with `__call__`, because CPython calls functions faster.
    """
    rules = Rules(default)
    cache, single = rules.cache, rules.single
    fill, fill_single = filler(cache, rules.find), filler(single, lambda cls: rules.find((cls,)))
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
