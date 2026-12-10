from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import IntEnum
from typing import Annotated, ClassVar

import pytest

from herogold.filtering import Engine, Filterable, QueryError, filterable, filterable_all, filters_for


class Priority(IntEnum):
    LOW = 1
    HIGH = 2


@dataclass(frozen=True)
class Tag:
    name: str


@filterable
@dataclass
class Ticket:
    id: Annotated[int, Filterable]
    title: Annotated[str, Filterable(search=True, doc="searched by bare words")]
    owner: Annotated[str | None, Filterable(name="by", doc="who owns it")]
    priority: Annotated[Priority, Filterable]
    status: str  # no marker: not filterable
    opened: date


TICKETS = [
    Ticket(1, "Login fails", "ana", Priority.HIGH, "open", date(2024, 1, 3)),
    Ticket(2, "Dark mode", None, Priority.LOW, "closed", date(2024, 2, 9)),
    Ticket(3, "Login page typo", "bob", Priority.LOW, "open", date(2024, 3, 21)),
]


@filterable_all
@dataclass
class Note:
    id: int
    body: str
    written: date
    tags: list[str]  # a multi-valued attribute of str
    author: Tag  # no parser: skipped
    kind: ClassVar[str] = "note"
    _private: int = 0


def test_only_marked_attributes_become_filters() -> None:
    names = [a.name for a in filters_for(Ticket).schema]
    assert names == ["id", "title", "by", "priority"]


def test_markers_carry_name_doc_and_search() -> None:
    schema = filters_for(Ticket).schema
    assert schema["by"].doc == "who owns it"
    assert [a.name for a in schema.search_attributes] == ["title"]


def test_marked_filters_run() -> None:
    engine = filters_for(Ticket)
    assert [t.id for t in engine.apply(TICKETS, "login by:ana")] == [1]
    assert [t.id for t in engine.apply(TICKETS, "-by:ana")] == [2, 3]
    assert [t.id for t in engine.apply(TICKETS, "priority:high")] == [1]
    assert [t.id for t in engine.apply(TICKETS, "id:>1")] == [2, 3]


def test_an_unmarked_attribute_is_an_unknown_filter() -> None:
    with pytest.raises(QueryError, match="unknown filter 'status'"):
        filters_for(Ticket).apply(TICKETS, "status:open")


def test_filterable_all_skips_unparsable_class_var_and_private_attributes() -> None:
    assert [a.name for a in filters_for(Note).schema] == ["id", "body", "written", "tags"]


def test_filterable_all_uses_defaults_only() -> None:
    schema = filters_for(Note).schema
    assert schema.search_attributes == ()
    assert all(a.doc == "" for a in schema)


def test_filterable_all_runs() -> None:
    notes = [Note(1, "a", date(2024, 1, 1), [], Tag("x")), Note(2, "B", date(2024, 2, 1), [], Tag("y"))]
    assert [n.id for n in filters_for(Note).apply(notes, "body:b written:>=2024-02-01")] == [2]


def test_the_two_styles_cannot_be_mixed() -> None:
    with pytest.raises(TypeError, match=r"can't be combined with Filterable markers \(id\)"):

        @filterable_all
        @dataclass
        class Mixed:
            id: Annotated[int, Filterable]
            status: str


def test_marker_style_needs_at_least_one_marker() -> None:
    with pytest.raises(TypeError, match="has no Annotated"):

        @filterable
        @dataclass
        class Unmarked:
            id: int


def test_filters_for_a_plain_class_raises() -> None:
    with pytest.raises(TypeError, match="int is not filterable"):
        filters_for(int)


def test_a_subclass_is_not_filterable_until_it_is_decorated() -> None:
    class Child(Ticket):
        pass

    with pytest.raises(TypeError, match="Child is not filterable"):
        filters_for(Child)


def test_decorating_a_class_twice_raises() -> None:
    with pytest.raises(TypeError, match="already filterable"):
        filterable(Ticket)


def test_two_classes_share_no_state() -> None:
    assert filters_for(Ticket) is not filters_for(Note)
    assert isinstance(filters_for(Ticket), Engine)


def test_custom_type_needs_a_parse_function() -> None:
    with pytest.raises(TypeError, match=r"Bad\.tag: no parser for .*Tag.*Filterable\(parse=\.\.\.\)"):

        @filterable
        @dataclass
        class Bad:
            tag: Annotated[Tag, Filterable]


def test_custom_type_with_parse_function() -> None:
    @filterable
    @dataclass
    class Tagged:
        tag: Annotated[Tag, Filterable(parse=Tag)]

    items = [Tagged(Tag("a")), Tagged(Tag("b"))]
    assert [i.tag.name for i in filters_for(Tagged).apply(items, "tag:b")] == ["b"]
    with pytest.raises(QueryError, match="'>' is not supported"):
        filters_for(Tagged).apply(items, "tag:>b")


def test_union_of_several_types_is_rejected() -> None:
    with pytest.raises(TypeError, match=r"Bad\.value: a union of several types"):

        @filterable
        @dataclass
        class Bad:
            value: Annotated[int | str, Filterable]


def test_marker_works_inside_and_outside_optional() -> None:
    @filterable
    @dataclass
    class Dated:
        a: Annotated[date, Filterable] | None
        b: Annotated[int | None, Filterable(name="bee")]

    assert [x.name for x in filters_for(Dated).schema] == ["a", "bee"]
