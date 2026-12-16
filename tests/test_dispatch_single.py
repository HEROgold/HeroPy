"""Run the documented behaviour of functools.singledispatch against fast_singledispatch.

Every test runs against both, so a `functools` pass with a `fast` failure is a gap in herogold.dispatch.
"""

from __future__ import annotations

import functools
from abc import ABC
from collections.abc import Callable, Iterable, Mapping, Sized
from types import MappingProxyType
from typing import Any
from unittest.mock import Mock

import pytest

from herogold.dispatch import fast_singledispatch
from herogold.dispatch._cache import MAX_CACHED, filler

type Dispatch = Callable[[Callable[..., Any]], Any]


class Base: ...


class Child(Base): ...


class GrandChild(Child): ...


@pytest.fixture(params=[functools.singledispatch, fast_singledispatch], ids=["functools", "fast"])
def dispatch(request: pytest.FixtureRequest) -> Dispatch:
    return request.param


@pytest.fixture
def fun(dispatch: Dispatch) -> Any:
    """Build a dispatcher that has only its default implementation."""

    @dispatch
    def describe(obj: object, *args: object, **kwargs: object) -> object:
        """Describe an object."""
        return ("default", args, kwargs) if args or kwargs else "default"

    return describe


# --- calling ---------------------------------------------------------------


def test_default_without_registrations(fun: Any) -> None:
    assert fun(1) == "default"


def test_exact_type(fun: Any) -> None:
    fun.register(int)(lambda _: "int")
    assert fun(1) == "int"


def test_unregistered_type_uses_default(fun: Any) -> None:
    fun.register(int)(lambda _: "int")
    assert fun("a") == "default"


def test_several_types(fun: Any) -> None:
    fun.register(int)(lambda _: "int")
    fun.register(str)(lambda _: "str")
    fun.register(list)(lambda _: "list")
    assert [fun(1), fun("a"), fun([]), fun(1.0)] == ["int", "str", "list", "default"]


def test_extra_arguments_reach_implementation(fun: Any) -> None:
    fun.register(int)(lambda x, y, *, z: (x, y, z))
    assert fun(1, 2, z=3) == (1, 2, 3)


def test_extra_arguments_reach_default(fun: Any) -> None:
    assert fun(1, 2, z=3) == ("default", (2,), {"z": 3})


def test_keyword_named_x_is_free_for_the_implementation(fun: Any) -> None:
    fun.register(int)(lambda _value, **kwargs: kwargs)
    assert fun(1, x=2) == {"x": 2}


def test_keyword_named_x_is_free_for_the_default(fun: Any) -> None:
    assert fun(1, x=2) == ("default", (), {"x": 2})


def test_no_arguments_raises_type_error(fun: Any) -> None:
    with pytest.raises(TypeError):
        fun()


def test_implementation_exception_propagates(fun: Any) -> None:
    def fail(_: int) -> None:
        msg = "inner"
        raise KeyError(msg)

    fun.register(int)(fail)
    with pytest.raises(KeyError, match="inner"):
        fun(1)


# --- inheritance -----------------------------------------------------------


def test_subclass_uses_parent_implementation(fun: Any) -> None:
    fun.register(Base)(lambda _: "base")
    assert fun(GrandChild()) == "base"


def test_bool_uses_int_implementation(fun: Any) -> None:
    fun.register(int)(lambda _: "int")
    assert fun(True) == "int"  # noqa: FBT003


@pytest.mark.parametrize("order", [(Base, Child), (Child, Base)], ids=["base-first", "child-first"])
def test_most_specific_parent_wins(fun: Any, order: tuple[type, ...]) -> None:
    for cls in order:
        fun.register(cls)(lambda _, name=cls.__name__: name)
    assert [fun(Base()), fun(Child()), fun(GrandChild())] == ["Base", "Child", "Child"]


def test_multiple_inheritance_follows_mro(fun: Any) -> None:
    class Left: ...

    class Right: ...

    class Both(Left, Right): ...

    fun.register(Right)(lambda _: "right")
    fun.register(Left)(lambda _: "left")
    assert fun(Both()) == "left"


def test_registering_object_replaces_default(fun: Any) -> None:
    fun.register(object)(lambda _: "object")
    assert fun(1) == "object"


def test_reported_class_is_used(fun: Any) -> None:
    """Singledispatch reads `__class__`, so proxies and Mock(spec=...) dispatch as what they mimic."""
    fun.register(Base)(lambda _: "base")
    assert fun(Mock(spec=Base())) == "base"


# --- abstract base classes -------------------------------------------------


def test_builtin_abc(fun: Any) -> None:
    fun.register(Mapping)(lambda _: "mapping")
    assert fun({}) == "mapping"


def test_specific_abc_beats_general_abc(fun: Any) -> None:
    fun.register(Sized)(lambda _: "sized")
    fun.register(Mapping)(lambda _: "mapping")
    assert [fun({}), fun([])] == ["mapping", "sized"]


def test_concrete_class_beats_abc(fun: Any) -> None:
    fun.register(dict)(lambda _: "dict")
    fun.register(Mapping)(lambda _: "mapping")
    assert fun({}) == "dict"


def test_virtual_subclass_registered_after_a_call(fun: Any) -> None:
    class Plugin(ABC): ...  # noqa: B024

    class Late: ...

    fun.register(Plugin)(lambda _: "plugin")
    assert fun(Late()) == "default"
    Plugin.register(Late)
    assert fun(Late()) == "plugin"


def test_ambiguous_abcs_raise(fun: Any) -> None:
    class Both:
        def __iter__(self) -> Any: ...
        def __len__(self) -> int: ...

    fun.register(Iterable)(lambda _: "iterable")
    fun.register(Sized)(lambda _: "sized")
    with pytest.raises(RuntimeError, match="Ambiguous dispatch"):
        fun(Both())


# --- forms of register -----------------------------------------------------


def test_register_returns_the_original_function(fun: Any) -> None:
    def impl(_: int) -> str:
        return "int"

    assert fun.register(int)(impl) is impl


def test_stacked_registration(fun: Any) -> None:
    @fun.register(float)
    @fun.register(int)
    def _(_: object) -> str:
        return "number"

    assert [fun(1), fun(1.0)] == ["number", "number"]


def test_functional_registration(fun: Any) -> None:
    fun.register(int, lambda _: "int")
    assert fun(1) == "int"


def test_registration_by_annotation(fun: Any) -> None:
    @fun.register
    def _(_: int) -> str:
        return "int"

    assert fun(1) == "int"


def test_registration_by_union_annotation(fun: Any) -> None:
    @fun.register
    def _(_: int | list) -> str:
        return "int or list"

    assert [fun(1), fun([]), fun("a")] == ["int or list", "int or list", "default"]


def test_registration_with_union_argument(fun: Any) -> None:
    fun.register(int | list)(lambda _: "int or list")
    assert [fun(1), fun([])] == ["int or list", "int or list"]


def test_none_type(fun: Any) -> None:
    fun.register(type(None))(lambda _: "none")
    assert fun(None) == "none"


def test_reregistration_replaces(fun: Any) -> None:
    fun.register(int)(lambda _: "old")
    assert fun(1) == "old"
    fun.register(int)(lambda _: "new")
    assert fun(1) == "new"


def test_registration_after_a_call(fun: Any) -> None:
    fun.register(Base)(lambda _: "base")
    assert fun(Child()) == "base"
    fun.register(Child)(lambda _: "child")
    assert fun(Child()) == "child"


@pytest.mark.parametrize("bad", [42, "int", list[int]], ids=repr)
def test_invalid_type_is_rejected(fun: Any, bad: object) -> None:
    with pytest.raises(TypeError):
        fun.register(bad)(lambda _: None)


def test_missing_annotation_is_rejected(fun: Any) -> None:
    with pytest.raises(TypeError):
        fun.register(lambda _: None)


# --- several dispatchers ---------------------------------------------------


def test_dispatchers_do_not_share_implementations(dispatch: Dispatch) -> None:
    first = dispatch(lambda _: "first default")
    second = dispatch(lambda _: "second default")
    first.register(int)(lambda _: "first int")
    second.register(str)(lambda _: "second str")
    assert [first(1), first("a")] == ["first int", "first default"]
    assert [second(1), second("a")] == ["second default", "second str"]


# --- introspection ---------------------------------------------------------


def test_dispatch_returns_the_implementation(fun: Any) -> None:
    def impl(_: int) -> str:
        return "int"

    fun.register(int)(impl)
    assert fun.dispatch(int) is impl
    assert fun.dispatch(bool) is impl


def test_registry_is_a_read_only_view(fun: Any) -> None:
    def impl(_: int) -> str:
        return "int"

    fun.register(int)(impl)
    assert isinstance(fun.registry, MappingProxyType)
    assert fun.registry[int] is impl
    assert object in fun.registry


def test_metadata_is_copied_from_the_default(fun: Any) -> None:
    assert fun.__name__ == "describe"
    assert fun.__doc__ == "Describe an object."
    assert fun.__module__ == __name__
    assert callable(fun.__wrapped__)


# --- the cache ---------------------------------------------------------------


def test_more_classes_than_the_cache_holds(fun: Any) -> None:
    """Past the limit the dispatcher goes back to functools, and must still see later registrations."""

    class Plugin(ABC): ...  # noqa: B024

    class Late: ...

    fun.register(Base)(lambda _: "base")
    fun.register(Plugin)(lambda _: "plugin")
    values = [type(f"T{i}", (Base,), {})() for i in range(2 * MAX_CACHED + 10)]
    assert {fun(value) for value in values} == {"base"}
    assert fun(Late()) == "default"
    Plugin.register(Late)
    assert fun(Late()) == "plugin"
    fun.register(type(values[0]))(lambda _: "first")
    assert [fun(values[0]), fun(values[1])] == ["first", "base"]
    fun._clear_cache()
    assert [fun(values[0]), fun(values[1])] == ["first", "base"]


def test_clear_cache_keeps_registrations(fun: Any) -> None:
    fun.register(int)(lambda _: "int")
    assert fun(1) == "int"
    fun._clear_cache()
    assert fun(1) == "int"


def test_filler_stays_bounded() -> None:
    cache: dict[int, Any] = {}
    overflows = []
    fill = filler(cache, lambda key: lambda: key, lambda: overflows.append(1))
    assert all(fill(key)() == key for key in range(2 * MAX_CACHED + 5))
    assert len(cache) <= MAX_CACHED
    assert overflows == [1]


def test_late_virtual_subclass_of_an_abc_registered_in_a_union() -> None:
    """Only for fast_singledispatch. functools misses the late registration."""

    class Plugin(ABC): ...  # noqa: B024

    class Late: ...

    fun = fast_singledispatch(lambda _: "default")
    fun.register(Plugin | int)(lambda _: "plugin")
    assert fun(Late()) == "default"
    Plugin.register(Late)
    assert fun(Late()) == "plugin"
