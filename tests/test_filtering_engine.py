from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum, IntEnum

import pytest

from herogold.filtering import Attribute, Engine, QueryError, Schema
from herogold.filtering.core import And, Condition, Not, Op, Or
from herogold.filtering.engine import PredicateCompiler
from herogold.logic.predicate import Predicate


class Priority(IntEnum):
    LOW = 1
    MEDIUM = 2
    HIGH = 3


class State(Enum):
    OPEN = 1
    CLOSED = 2


@dataclass
class Ticket:
    id: int
    title: str
    body: str
    state: State
    priority: Priority
    owner: str | None
    opened: date


TICKETS = [
    Ticket(1, "Login fails", "stack trace", State.OPEN, Priority.HIGH, "ana", date(2024, 1, 3)),
    Ticket(2, "Dark mode", "needs design", State.CLOSED, Priority.LOW, None, date(2024, 2, 9)),
    Ticket(3, "Login page typo", "copy fix", State.OPEN, Priority.MEDIUM, "bob", date(2024, 3, 21)),
    Ticket(4, "SLOW search", "index missing", State.OPEN, Priority.HIGH, "Ana", date(2024, 4, 2)),
]


def make_engine() -> Engine[Ticket]:
    schema = Schema.from_class(Ticket, search=["title", "body"])

    @schema.attribute("age", int, doc="days since the first ticket")
    def _age(ticket: Ticket) -> int:
        return (ticket.opened - TICKETS[0].opened).days

    return Engine(schema)


ENGINE = make_engine()


def ids(query: str) -> list[int]:
    return [t.id for t in ENGINE.apply(TICKETS, query)]


def test_empty_query_returns_every_item_in_order() -> None:
    assert ids("") == [1, 2, 3, 4]


def test_equality_ignores_case_for_strings() -> None:
    assert ids("owner:ANA") == [1, 4]
    assert ids('title:"slow SEARCH"') == [4]


def test_enums_match_by_member_name_without_case() -> None:
    assert ids("state:open") == [1, 3, 4]
    assert ids("state:CLOSED") == [2]


def test_ordering_follows_the_value_type() -> None:
    assert ids("priority:>=medium") == [1, 3, 4]
    assert ids("opened:<2024-03-01") == [1, 2]


def test_range_is_inclusive() -> None:
    assert ids("id:2..3") == [2, 3]
    assert ids("opened:2024-01-03..2024-03-21") == [1, 2, 3]


def test_comma_matches_either_value() -> None:
    assert ids("id:1,4") == [1, 4]


def test_a_missing_value_never_matches_a_condition() -> None:
    assert ids("owner:ana") == [1, 4]
    assert ids("owner:>a") == [1, 3, 4]


def test_negation_keeps_items_with_a_missing_value() -> None:
    assert ids("-owner:ana") == [2, 3]


def test_search_text_ignores_case_and_every_word_must_match() -> None:
    assert ids("login") == [1, 3]
    assert ids("LOGIN typo") == [3]
    assert ids("index") == [4]  # found in the body, the second search attribute


def test_quoted_phrase_is_one_search_text() -> None:
    assert ids('"dark mode"') == [2]
    assert ids('"mode dark"') == []


def test_or_and_groups() -> None:
    assert ids("state:closed OR priority:high") == [1, 2, 4]
    assert ids("(state:closed OR priority:high) owner:ana") == [1, 4]
    assert ids("-(state:open owner:ana)") == [2, 3]


def test_computed_attribute() -> None:
    assert ids("age:>60") == [3, 4]


def test_bare_words_need_a_search_attribute() -> None:
    engine = Engine(Schema.from_class(Ticket))
    with pytest.raises(QueryError, match="needs a search attribute"):
        engine.apply(TICKETS, "login")


def test_parse_and_predicate_are_cached_per_query() -> None:
    assert ENGINE.parse("id:1") is ENGINE.parse("id:1")
    assert ENGINE.predicate("id:1") is ENGINE.predicate("id:1")
    assert ENGINE.predicate("id:1") is not ENGINE.predicate("id:2")


def test_a_bad_query_is_not_cached_as_a_result() -> None:
    for _ in range(2):
        with pytest.raises(QueryError):
            ENGINE.apply(TICKETS, "nope:1")


def test_matches_returns_a_predicate_that_combines() -> None:
    first = TICKETS[0]
    is_open = ENGINE.matches(first, "state:open")
    assert isinstance(is_open, Predicate)
    assert is_open() is True
    assert (is_open & ENGINE.matches(first, "owner:bob"))() is False
    assert (is_open | ENGINE.matches(first, "owner:bob"))() is True
    assert (~ENGINE.matches(first, "state:closed"))() is True


def test_compiler_rejects_an_unknown_node() -> None:
    with pytest.raises(TypeError, match="unknown node"):
        PredicateCompiler(ENGINE.schema).compile("not a node")  # ty: ignore[invalid-argument-type]


def test_empty_and_matches_everything_and_not_inverts() -> None:
    assert PredicateCompiler(ENGINE.schema).build(And(()))(TICKETS[0]) is True
    assert PredicateCompiler(ENGINE.schema).build(Or(()))(TICKETS[0]) is False
    condition = Condition(ENGINE.schema["id"], Op.EQ, 1)
    assert PredicateCompiler(ENGINE.schema).build(Not(condition))(TICKETS[0]) is False


def test_values_that_are_not_plain_numbers_or_strings_are_bound_by_name() -> None:
    # An IntEnum member is an int, but compile() only accepts exact built-in constants.
    assert ids("priority:high") == [1, 4]
    assert ids("opened:2024-03-21") == [3]


def test_a_custom_getter_is_called_for_every_item() -> None:
    schema = Schema(Ticket, [Attribute.build("shout", str, getter=lambda t: t.title.upper())])
    assert [t.id for t in Engine(schema).apply(TICKETS, 'shout:"login fails"')] == [1]


def test_a_dotted_source_reads_through_nested_attributes() -> None:
    @dataclass
    class Wrapper:
        ticket: Ticket

    schema = Schema(Wrapper, [Attribute.build("owner", str, source="ticket.owner")])
    wrapped = [Wrapper(t) for t in TICKETS]
    assert [w.ticket.id for w in Engine(schema).apply(wrapped, "owner:bob")] == [3]


def test_source_and_getter_cannot_both_be_given() -> None:
    with pytest.raises(TypeError, match="source or getter, not both"):
        Attribute.build("x", str, source="x", getter=str)
