"""Module for enhancing python's error handling capabilities.

Decorators with_exception(), with_group()
to wrap functions and handle exceptions in a more structured way.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Any, Protocol, cast, overload

from herogold.asynchronous import dual_wraps

if sys.version_info >= (3, 13):
    from warnings import deprecated
else:
    from typing_extensions import deprecated

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Coroutine, Iterable


class HerogoldError(Exception):
    """Base class for every exception raised by the herogold package."""


class KnownExceptionDecorator[E: Exception](Protocol):
    """Decorator returned by :func:`with_known_exception`, typed separately for sync and async functions."""

    @overload
    def __call__[**P, T](self, func: Callable[P, Coroutine[Any, Any, T]], /) -> Callable[P, Coroutine[Any, Any, T | E]]: ...
    @overload
    def __call__[**P, T](self, func: Callable[P, T], /) -> Callable[P, T | E]: ...


def with_known_exception[E: Exception](*exceptions: type[E]) -> KnownExceptionDecorator[E]:
    """Wrap a function and returns any thrown exception if it's any instance of the provided exception types.

    Supports both sync and async functions.
    """
    exception_types = tuple(exceptions)

    def classify[T](result: T | Exception) -> T | E:
        """Ensure result is either the expected type or one of the known exception types."""
        if isinstance(result, exception_types):
            return result
        if isinstance(result, Exception):
            raise result
        return result

    def with_exception[**P, T](func: Callable[P, T]) -> Callable[P, T | E]:
        """Wrap a function and returns any thrown exception."""

        def sync_wrapper(*args: P.args, **kwargs: P.kwargs) -> T | E:
            return classify(_return_exception(func, *args, **kwargs))

        async def async_wrapper(*args: P.args, **kwargs: P.kwargs) -> T | E:
            a_func = cast("Callable[P, Awaitable[T]]", func)
            return classify(await a_return_exception(a_func, *args, **kwargs))

        return dual_wraps(func, sync_wrapper, async_wrapper)

    return cast("KnownExceptionDecorator[E]", with_exception)


def _with_group[**P, T, E: Exception](func: Callable[P, Iterable[T | E]]) -> Callable[P, Iterable[T] | ExceptionGroup[E]]:
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> Iterable[T] | ExceptionGroup[E]:
        results: Iterable[T | E] = func(*args, **kwargs)
        exceptions: list[E] = []
        values: list[T] = []

        for i in results:
            if isinstance(i, Exception):
                # TD: Bugreport, Cant use isinstance on typevar E, only on Exception
                # But we KNOW i is of type E as E is the only valid option for Exception.
                # due to results only containing T | E, where E must be a subclass of Exception.
                exceptions.append(i)  # ty: ignore[invalid-argument-type]
            else:
                values.append(i)

        if exceptions:
            msg = "Multiple exceptions occurred"
            return ExceptionGroup(msg, exceptions)

        return values

    return wrapper


@deprecated("Use with_exception_group instead. This function will be removed in V8.x.x")
def with_group[**P, T, E: Exception](func: Callable[P, Iterable[T | E]]) -> Callable[P, Iterable[T] | ExceptionGroup[E]]:
    """Collect exceptions from an iterable of results and raise them as an ExceptionGroup."""
    return _with_group(func)  # ty: ignore[invalid-explicit-return]


with_exception_group = _with_group


@overload
def with_exception[**P, T](func: Callable[P, Awaitable[T]]) -> Callable[P, Awaitable[T | Exception]]: ...
@overload
def with_exception[**P, T](func: Callable[P, T]) -> Callable[P, T | Exception]: ...
def with_exception[**P, T](func: Callable[P, T]) -> Callable[P, T | Exception]:
    """Wrap a function and returns any thrown exception.

    Supports both sync and async functions.
    """

    def sync_wrapper(*args: P.args, **kwargs: P.kwargs) -> T | Exception:
        return _return_exception(func, *args, **kwargs)

    async def async_wrapper(*args: P.args, **kwargs: P.kwargs) -> T | Exception:
        a_func = cast("Callable[P, Awaitable[T]]", func)
        return await a_return_exception(a_func, *args, **kwargs)

    return dual_wraps(func, sync_wrapper, async_wrapper)


async def a_return_exception[**P, T](
    func: Callable[P, Awaitable[T]],
    *args: P.args,
    **kwargs: P.kwargs,
) -> T | Exception:
    """Await func and return any exception it raises, instead of letting it propagate."""
    try:
        return await func(*args, **kwargs)
    except Exception as e:  # noqa: BLE001
        return e


def _return_exception[**P, T](func: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T | Exception:
    """Call func and return any exception it raises, instead of letting it propagate."""
    try:
        return func(*args, **kwargs)
    except Exception as e:  # noqa: BLE001
        return e
