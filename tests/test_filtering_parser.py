from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import IntEnum

import pytest

from herogold.filtering import Attribute, QueryError, Schema
from herogold.filtering.core import And, Condition, Not, Op, Or, SearchText
from herogold.filtering.parser import parse, tokenize


class Priority(IntEnum):
    LOW = 1
    MEDIUM = 2
    HIGH = 3


@dataclass(frozen=True)
class Tag:
    name: str  # a dataclass has __eq__ but no ordering


@dataclass
class Item:
    n: int
    name: str
    day: date
    prio: Priority


SCHEMA = Schema.from_class(Item, search=["name"])
SCHEMA.register(Attribute.build("tag", Tag, getter=lambda item: Tag(item.name), parse=Tag))
N, NAME, DAY, PRIO, TAG = (SCHEMA[key] for key in ("n", "name", "day", "prio", "tag"))


def test_tokenize_splits_words_groups_and_keeps_quoted_spaces() -> None:
    tokens = [(t.kind, t.text) for t in tokenize('a:1 "b c" (d:2)')]
    assert tokens == [("word", "a:1"), ("word", '"b c"'), ("(", "("), ("word", "d:2"), (")", ")")]


def test_tokenize_records_positions() -> None:
    assert [t.pos for t in tokenize("ab (c)")] == [0, 3, 4, 5]


def test_equality_is_the_default_operator() -> None:
    assert parse(SCHEMA, "n:3") == Condition(N, Op.EQ, 3)


@pytest.mark.parametrize(
    ("text", "op"),
    [("n:>3", Op.GT), ("n:>=3", Op.GE), ("n:<3", Op.LT), ("n:<=3", Op.LE)],
)
def test_comparison_prefixes(text: str, op: Op) -> None:
    assert parse(SCHEMA, text) == Condition(N, op, 3)


def test_range_is_inclusive_on_both_ends() -> None:
    assert parse(SCHEMA, "n:1..5") == And((Condition(N, Op.GE, 1), Condition(N, Op.LE, 5)))


def test_comma_means_either_value() -> None:
    assert parse(SCHEMA, "n:1,2") == Or((Condition(N, Op.EQ, 1), Condition(N, Op.EQ, 2)))


def test_dates_and_enum_names_are_parsed() -> None:
    assert parse(SCHEMA, "day:2024-03-01") == Condition(DAY, Op.EQ, date(2024, 3, 1))
    assert parse(SCHEMA, "prio:>=MEDIUM") == Condition(PRIO, Op.GE, Priority.MEDIUM)


def test_minus_negates_an_attribute_or_a_group() -> None:
    assert parse(SCHEMA, "-n:1") == Not(Condition(N, Op.EQ, 1))
    assert parse(SCHEMA, "-(n:1 OR n:2)") == Not(Or((Condition(N, Op.EQ, 1), Condition(N, Op.EQ, 2))))


def test_a_repeated_minus_negates_again() -> None:
    assert parse(SCHEMA, "--n:1") == Not(Not(Condition(N, Op.EQ, 1)))
    assert parse(SCHEMA, "---n:1") == Not(Not(Not(Condition(N, Op.EQ, 1))))


def test_a_repeated_minus_before_a_group_negates_again() -> None:
    assert parse(SCHEMA, "--(n:1)") == Not(Not(Condition(N, Op.EQ, 1)))


def test_and_binds_tighter_than_or() -> None:
    one, two, three = (Condition(N, Op.EQ, i) for i in (1, 2, 3))
    assert parse(SCHEMA, "n:1 n:2 OR n:3") == Or((And((one, two)), three))


def test_parentheses_group() -> None:
    one, two = Condition(N, Op.EQ, 1), Condition(N, Op.EQ, 2)
    assert parse(SCHEMA, "(n:1 OR n:2) foo") == And((Or((one, two)), SearchText("foo")))


def test_bare_words_become_lowercase_search_text() -> None:
    assert parse(SCHEMA, "Hello") == SearchText("hello")


def test_quoted_value_keeps_spaces_and_operator_characters() -> None:
    assert parse(SCHEMA, 'name:"a b"') == Condition(NAME, Op.EQ, "a b")
    assert parse(SCHEMA, 'name:">x"') == Condition(NAME, Op.EQ, ">x")


def test_empty_query_matches_everything() -> None:
    assert parse(SCHEMA, "") == And(())
    assert parse(SCHEMA, "   ") == And(())


def test_quoting_a_word_with_a_colon_makes_it_search_text() -> None:
    assert parse(SCHEMA, '"lable:1"') == SearchText("lable:1")
    assert parse(SCHEMA, '-"lable:1"') == Not(SearchText("lable:1"))


def test_a_colon_after_a_non_identifier_is_plain_text() -> None:
    assert parse(SCHEMA, "12:30") == SearchText("12:30")


def test_unknown_filter_lists_the_known_ones() -> None:
    with pytest.raises(QueryError, match=r"unknown filter 'lable'.*known: day, n, name, prio, tag") as info:
        parse(SCHEMA, "lable:1")
    assert info.value.pos == 0


@pytest.mark.parametrize(
    ("query", "message"),
    [
        ("n:abc", "invalid value 'abc'"),
        ("prio:urgent", "expected one of low, medium, high"),
        ("day:2024-13-01", "invalid value"),
        ("tag:>x", "'>' is not supported"),
        ("n:", "needs a value"),
        ("n:1..", "invalid value ''"),
        ("(n:1", "missing '\\)'"),
        ("n:1)", "unexpected '\\)'"),
        ("()", "empty group"),
        ("OR n:1", "OR needs a term on both sides"),
        ("n:1 OR", "OR needs a term on both sides"),
        ("-", "needs something to negate"),
    ],
)
def test_bad_queries_raise_query_error(query: str, message: str) -> None:
    with pytest.raises(QueryError, match=message):
        parse(SCHEMA, query)


def test_error_position_points_at_the_word() -> None:
    with pytest.raises(QueryError) as info:
        parse(SCHEMA, "n:1 n:abc")
    assert info.value.pos == 4
