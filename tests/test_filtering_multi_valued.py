"""An attribute that holds a collection matches when any element matches."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from typing import Annotated

import pytest

from herogold.filtering import Attribute, Engine, Filterable, QueryError, Schema, filterable, filterable_all, filters_for
from herogold.filtering.core import COMPARISONS, Op, split_type


@filterable_all
@dataclass
class Issue:
    id: int
    labels: list[str]


ISSUES = [
    Issue(1, ["bug", "UI"]),
    Issue(2, ["docs"]),
    Issue(3, []),
]


def ids(query: str) -> list[int]:
    return [i.id for i in filters_for(Issue).apply(ISSUES, query)]


def test_any_element_matches() -> None:
    assert ids("labels:bug") == [1]
    assert ids("labels:ui") == [1]  # strings ignore case


def test_comma_means_either_value() -> None:
    assert ids("labels:bug,docs") == [1, 2]


def test_two_conditions_need_two_elements() -> None:
    assert ids("labels:bug labels:docs") == []
    assert ids("labels:bug labels:ui") == [1]


def test_minus_means_no_element_matches_and_includes_empty_collections() -> None:
    assert ids("-labels:bug") == [2, 3]


def test_an_empty_collection_never_matches_a_positive_condition() -> None:
    assert 3 not in ids("labels:bug OR labels:docs")


@pytest.mark.parametrize(
    "hint",
    [list[str], set[str], frozenset[str], Sequence[str], Collection[str], Iterable[str], AbstractSet[str]],
)
def test_collection_types_are_inferred(hint: object) -> None:
    assert split_type(hint) == (str, True)


def test_a_variable_length_tuple_is_a_collection() -> None:
    assert split_type(tuple[int, ...]) == (int, True)


@pytest.mark.parametrize("hint", [str, bytes, Mapping[str, int], dict[str, int], tuple[int, str], int | None])
def test_other_types_are_single_values(hint: object) -> None:
    assert split_type(hint)[1] is False


def test_ordering_compares_each_element() -> None:
    @dataclass
    class Scores:
        values: list[int]

    engine = Engine(Schema(Scores, [Attribute.build("score", list[int], source="values")]))
    rows = [Scores([1, 2]), Scores([9]), Scores([])]
    assert engine.apply(rows, "score:>5") == [rows[1]]


def test_a_getter_can_return_a_collection_with_many() -> None:
    @dataclass
    class Box:
        words: str

    schema = Schema(Box, [Attribute.build("word", str, getter=lambda b: b.words.split(), many=True)])
    boxes = [Box("a b"), Box("c")]
    assert Engine(schema).apply(boxes, "word:b") == [boxes[0]]


def test_none_instead_of_a_collection_counts_as_empty() -> None:
    @dataclass
    class Box:
        tags: list[str] | None

    engine = Engine(Schema(Box, [Attribute.build("tag", list[str], source="tags")]))
    rows = [Box(None), Box(["x"])]
    assert engine.apply(rows, "tag:x") == [rows[1]]
    assert engine.apply(rows, "-tag:x") == [rows[0]]


def test_marker_on_a_collection() -> None:
    @filterable
    @dataclass
    class Post:
        tags: Annotated[list[str], Filterable(search=True)]

    posts = [Post(["python"]), Post(["rust"])]
    assert filters_for(Post).apply(posts, "tags:rust") == [posts[1]]
    assert filters_for(Post).apply(posts, "pyth") == [posts[0]]  # bare words search elements


def test_describe_shows_that_the_attribute_is_multi_valued() -> None:
    assert "strs" in filters_for(Issue).schema.describe()


def test_a_union_of_element_types_is_rejected() -> None:
    with pytest.raises(TypeError, match="union"):
        Attribute.build("x", list[int | str])


def test_bare_words_without_search_attributes_still_raise() -> None:
    with pytest.raises(QueryError, match="search attribute"):
        filters_for(Issue).apply(ISSUES, "bug")


def test_shared_comparisons_back_the_operators() -> None:
    assert {op.func for op in Op} <= set(COMPARISONS.values())
    assert set(COMPARISONS) == {"eq", "ne", "gt", "ge", "lt", "le"}
