"""Random query trees must give the same answer as evaluating the tree directly."""

from __future__ import annotations

import operator
from dataclasses import dataclass
from itertools import product
from typing import TYPE_CHECKING

from hypothesis import given
from hypothesis import strategies as st

from herogold.filtering import filterable_all, filters_for

if TYPE_CHECKING:
    from collections.abc import Callable

type Tree = tuple


@filterable_all
@dataclass
class Row:
    a: int
    b: int


ROWS = [Row(a, b) for a, b in product(range(10), repeat=2)]
COMPARE: dict[str, Callable[[int, int], bool]] = {
    "": operator.eq,
    ">": operator.gt,
    ">=": operator.ge,
    "<": operator.lt,
    "<=": operator.le,
}

leaf = st.tuples(st.just("leaf"), st.sampled_from(["a", "b"]), st.sampled_from(list(COMPARE)), st.integers(0, 9))
trees = st.recursive(
    leaf,
    lambda children: st.one_of(
        st.tuples(st.just("not"), children),
        st.tuples(st.just("and"), st.lists(children, min_size=2, max_size=3)),
        st.tuples(st.just("or"), st.lists(children, min_size=2, max_size=3)),
    ),
    max_leaves=8,
)


def render(tree: Tree) -> str:
    match tree:
        case ("leaf", key, op, value):
            return f"{key}:{op}{value}"
        case ("not", child):
            return f"-{render(child)}"
        case ("and", children):
            return "(" + " ".join(render(c) for c in children) + ")"
        case ("or", children):
            return "(" + " OR ".join(render(c) for c in children) + ")"
    msg = f"bad tree {tree!r}"
    raise AssertionError(msg)


def evaluate(tree: Tree, row: Row) -> bool:
    match tree:
        case ("leaf", key, op, value):
            return COMPARE[op](getattr(row, key), value)
        case ("not", child):
            return not evaluate(child, row)
        case ("and", children):
            return all(evaluate(c, row) for c in children)
        case ("or", children):
            return any(evaluate(c, row) for c in children)
    msg = f"bad tree {tree!r}"
    raise AssertionError(msg)


@given(trees)
def test_query_text_gives_the_same_rows_as_direct_evaluation(tree: Tree) -> None:
    engine = filters_for(Row)
    expected = [row for row in ROWS if evaluate(tree, row)]
    assert engine.apply(ROWS, render(tree)) == expected


@given(trees)
def test_matches_agrees_with_apply(tree: Tree) -> None:
    engine = filters_for(Row)
    query = render(tree)
    assert [row for row in ROWS if engine.matches(row, query)()] == engine.apply(ROWS, query)
