"""Test dispatch on the classes of several arguments."""

from __future__ import annotations

from abc import ABC
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import Any

import pytest

from herogold.dispatch import MultiDispatcher, fast_multidispatch


class Base: ...


class Child(Base): ...


@pytest.fixture
def fun(dispatch: Callable[..., Any]) -> Any:
    def combine(a: object, b: object) -> str:
        """Combine two objects."""
        return "default"

    return dispatch(combine)


@pytest.fixture
def dispatch() -> Callable[..., Any]:
    return fast_multidispatch


# --- calling ---------------------------------------------------------------


def test_default(fun: Any) -> None:
    assert fun(1, 2) == "default"


def test_both_arguments_select_the_implementation(fun: Any) -> None:
    fun.register(int, int)(lambda _a, _b: "int int")
    fun.register(int, str)(lambda _a, _b: "int str")
    fun.register(str, int)(lambda _a, _b: "str int")
    assert [fun(1, 1), fun(1, "a"), fun("a", 1), fun("a", "a")] == ["int int", "int str", "str int", "default"]


def test_repeated_calls_give_the_same_result(fun: Any) -> None:
    fun.register(int, str)(lambda a, b: (a, b))
    assert [fun(1, "a"), fun(2, "b")] == [(1, "a"), (2, "b")]


def test_keyword_arguments_reach_implementation(fun: Any) -> None:
    fun.register(int, int)(lambda _a, _b, *, scale=1: scale)
    assert fun(1, 1, scale=5) == 5


@pytest.mark.parametrize("warm", [False, True], ids=["first-call", "cached-call"])
def test_key_error_in_implementation_runs_it_once(fun: Any, *, warm: bool) -> None:
    calls: list[int] = []

    def lookup(a: int, _b: int) -> str:
        calls.append(a)
        return {0: "found"}[a]

    fun.register(int, int)(lookup)
    if warm:
        assert fun(0, 0) == "found"
        calls.clear()
    with pytest.raises(KeyError):
        fun(1, 0)
    assert calls == [1]


# --- number of arguments ---------------------------------------------------


@pytest.mark.parametrize("count", [1, 2, 3, 4])
def test_argument_count(dispatch: Callable[..., Any], count: int) -> None:
    fun = dispatch(lambda *_: "default")
    fun.register(*[int] * count)(lambda *args: len(args))
    assert fun(*range(count)) == count


def test_mixed_argument_counts(dispatch: Callable[..., Any]) -> None:
    fun = dispatch(lambda *_: "default")
    fun.register(int, int)(lambda _a, _b: "two")
    fun.register(int, int, int)(lambda _a, _b, _c: "three")
    assert [fun(1, 1), fun(1, 1, 1)] == ["two", "three"]


# --- inheritance -----------------------------------------------------------


def test_subclasses_use_parent_implementation(fun: Any) -> None:
    fun.register(Base, Base)(lambda _a, _b: "base")
    assert [fun(Child(), Child()), fun(Base(), Child())] == ["base", "base"]


@pytest.mark.parametrize("order", [(Base, Child), (Child, Base)], ids=["general-first", "specific-first"])
def test_most_specific_wins(fun: Any, order: tuple[type, ...]) -> None:
    for cls in order:
        fun.register(cls, cls)(lambda _a, _b, name=cls.__name__: name)
    assert [fun(Child(), Child()), fun(Base(), Base())] == ["Child", "Base"]


def test_ambiguous_call_raises(fun: Any) -> None:
    fun.register(Base, Child)(lambda _a, _b: "base child")
    fun.register(Child, Base)(lambda _a, _b: "child base")
    with pytest.raises(TypeError):
        fun(Child(), Child())


def test_abc(fun: Any) -> None:
    fun.register(Mapping, Mapping)(lambda _a, _b: "mappings")
    assert fun({}, {}) == "mappings"


def test_no_match_raises_type_error() -> None:
    fun = fast_multidispatch()
    fun.register(int, int)(lambda _a, _b: "ints")
    with pytest.raises(TypeError, match="No matching dispatch"):
        fun("a", "b")


# --- forms of register -----------------------------------------------------


def test_default_as_decorator(dispatch: Callable[..., Any]) -> None:
    @dispatch
    def fun(a: object, b: object) -> str:
        return "default"

    assert fun(1, 1) == "default"


def test_registration_by_annotation(fun: Any) -> None:
    @fun.register
    def _(a: int, b: str) -> str:
        return "int str"

    assert fun(1, "a") == "int str"


def test_union(fun: Any) -> None:
    fun.register(int | str, int)(lambda _a, _b: "union")
    assert [fun(1, 1), fun("a", 1), fun([], 1)] == ["union", "union", "default"]


def test_parametrised_generic(fun: Any) -> None:
    fun.register(list[int], int)(lambda _a, _b: "list of int")
    assert [fun([1], 1), fun(["a"], 1)] == ["list of int", "default"]


def test_register_returns_a_callable_for_stacking(fun: Any) -> None:
    @fun.register(str, str)
    @fun.register(int, int)
    def _(_a: object, _b: object) -> str:
        return "same"

    assert [fun(1, 1), fun("a", "a")] == ["same", "same"]


def test_reregistration_after_a_call(fun: Any) -> None:
    fun.register(int, int)(lambda _a, _b: "old")
    assert fun(1, 1) == "old"
    fun.register(int, int)(lambda _a, _b: "new")
    assert fun(1, 1) == "new"


def test_more_specific_registration_after_a_call(fun: Any) -> None:
    fun.register(Base, Base)(lambda _a, _b: "base")
    assert fun(Child(), Child()) == "base"
    fun.register(Child, Child)(lambda _a, _b: "child")
    assert fun(Child(), Child()) == "child"


def test_exact_classes_win_over_wider_and_shorter_rules(fast: MultiDispatcher) -> None:
    fast.register(Base)(lambda *_: "one base")
    fast.register(Child, Child)(lambda *_: "children")
    fast.register(Base, Base)(lambda *_: "bases")
    assert [fast(Child(), Child()), fast(Base(), Child()), fast(Child())] == ["children", "bases", "one base"]


def test_value_rule_registered_after_an_exact_call(fast: MultiDispatcher) -> None:
    fast.register(list, int)(lambda *_: "list")
    assert fast([1], 1) == "list"
    fast.register(list[int], int)(lambda *_: "list of int")
    assert [fast([1], 1), fast(["a"], 1)] == ["list of int", "list"]


# --- methods, isolation, metadata ------------------------------------------


def test_as_a_method(fun: Any) -> None:
    """As a method, `self` is the first dispatched argument."""
    owner = type("Owner", (), {"combine": fun})
    assert owner().combine(1) == "default"


def test_dispatchers_do_not_share_implementations(dispatch: Callable[..., Any]) -> None:
    first, second = dispatch(lambda _a, _b: "default"), dispatch(lambda _a, _b: "default")
    first.register(int, int)(lambda _a, _b: "first")
    assert [first(1, 1), second(1, 1)] == ["first", "default"]


def test_metadata(fun: Any) -> None:
    assert fun.__name__ == "combine"
    assert "Combine two objects." in fun.__doc__


# --- arguments and generics ----------------------------------------------------


def test_keyword_arguments_take_part_in_dispatch(fun: Any) -> None:
    @fun.register(int, int)
    def _(a: int, b: int) -> tuple[int, int]:
        return a, b

    assert [fun(1, b=2), fun(b=2, a=1), fun("x", b=2)] == [(1, 2), (1, 2), "default"]


def test_extra_positional_arguments_pass_through(fun: Any) -> None:
    fun.register(int, int)(lambda _a, _b, c=0: c)
    assert fun(1, 1, 5) == 5


@pytest.mark.parametrize(
    ("hint", "match", "other"),
    [
        (dict[str, int], {"a": 1}, {1: 1}),
        (tuple[int, str], (1, "a"), (1, 1)),
        (tuple[int, ...], (1, 2, 3), ("a",)),
        (set[int], {1}, {"a"}),
        (list[int] | str, "text", ["a"]),
    ],
    ids=str,
)
def test_generic_forms(fun: Any, hint: Any, match: object, other: object) -> None:
    fun.register(hint, int)(lambda _a, _b: "match")
    assert [fun(match, 1), fun(other, 1)] == ["match", "default"]


def test_generic_beats_plain_class(fun: Any) -> None:
    fun.register(list[int], int)(lambda _a, _b: "list of int")
    fun.register(list, int)(lambda _a, _b: "list")
    assert [fun([1], 1), fun(["a"], 1)] == ["list of int", "list"]


# --- virtual subclasses, optional arguments and specificity ---------------------


@pytest.fixture
def fast() -> MultiDispatcher:
    return fast_multidispatch(lambda *_: "default")


def test_virtual_subclass_registered_after_a_call(fast: MultiDispatcher) -> None:
    class Plugin(ABC): ...  # noqa: B024

    class Late: ...

    fast.register(Plugin, Plugin)(lambda _a, _b: "plugin")
    assert fast(Late(), Late()) == "default"
    Plugin.register(Late)
    assert fast(Late(), Late()) == "plugin"


def test_none(fast: MultiDispatcher) -> None:
    fast.register(None, int)(lambda _a, _b: "none")
    assert [fast(None, 1), fast(1, 1)] == ["none", "default"]


def test_annotated_default_value_is_optional(fast: MultiDispatcher) -> None:
    @fast.register
    def _(a: int, b: int = 0) -> tuple[int, int]:
        return a, b

    assert [fast(1), fast(1, 2), fast("a")] == [(1, 0), (1, 2), "default"]


def test_nested_generic_specificity(fast: MultiDispatcher) -> None:
    fast.register(Sequence[int])(lambda _: "sequence of int")
    fast.register(tuple[int, ...])(lambda _: "ints")
    fast.register(tuple[int, int])(lambda _: "pair")
    assert [fast([1]), fast((1,)), fast((1, 2))] == ["sequence of int", "ints", "pair"]


@pytest.mark.parametrize("bad", [42, "int", Iterator[int], type[int]], ids=repr)
def test_invalid_type_is_rejected(fast: MultiDispatcher, bad: object) -> None:
    with pytest.raises(TypeError, match="Cannot dispatch on"):
        fast.register(bad, int)


def test_register_without_types_is_rejected(fast: MultiDispatcher) -> None:
    with pytest.raises(TypeError):
        fast.register()
    with pytest.raises(TypeError):
        fast.register(lambda _a, _b: None)


@pytest.mark.parametrize("order", [1, -1], ids=["general-first", "specific-first"])
def test_overlapping_generics_pick_the_most_specific(fast: MultiDispatcher, order: int) -> None:
    for cls in (object, Base, Child)[::order]:
        fast.register(list[cls])(lambda _, name=cls.__name__: name)
    assert [fast([Child()]), fast([Base()]), fast([1])] == ["Child", "Base", "object"]


def test_ambiguous_generics_raise(fast: MultiDispatcher) -> None:
    fast.register(list[Base], list[Child])(lambda _a, _b: "base child")
    fast.register(list[Child], list[Base])(lambda _a, _b: "child base")
    assert fast([Base()], [Child()]) == "base child"
    with pytest.raises(TypeError, match="Ambiguous"):
        fast([Child()], [Child()])


def test_no_generic_match_without_default_raises() -> None:
    fun = fast_multidispatch()
    fun.register(list[int])(lambda _: "ints")
    with pytest.raises(TypeError, match="No matching dispatch"):
        fun(["a"])


def test_late_virtual_subclass_inside_a_generic() -> None:
    class Plugin(ABC): ...  # noqa: B024

    class Late: ...

    fun = fast_multidispatch(lambda *_: "default")
    fun.register(list[Plugin])(lambda _: "plugins")
    assert fun([Late()]) == "default"
    Plugin.register(Late)
    assert fun([Late()]) == "plugins"
