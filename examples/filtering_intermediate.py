"""Intermediate filtering: choose the attributes, rename them, search text, and handle bad queries.

Run with `uv run python -m examples.filtering_intermediate`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum, IntEnum
from typing import Annotated

from herogold.filtering import Filterable, QueryError, filterable, filters_for


class State(Enum):
    OPEN = 1
    CLOSED = 2


class Priority(IntEnum):  # IntEnum can be ordered, so `priority:>=medium` works
    LOW = 1
    MEDIUM = 2
    HIGH = 3


@filterable  # only the attributes marked Filterable can be queried
@dataclass
class Issue:
    number: Annotated[int, Filterable]
    title: Annotated[str, Filterable(search=True, doc="bare words search the title")]
    state: Annotated[State, Filterable(name="is", doc="open or closed")]  # is:open
    priority: Annotated[Priority, Filterable]
    owner: Annotated[str | None, Filterable(name="by", doc="who owns it")]
    internal_notes: str  # not marked, so not queryable
    opened: Annotated[date, Filterable]


ISSUES = [
    Issue(1, "Crash on startup", State.OPEN, Priority.HIGH, "ana", "n/a", date(2024, 1, 10)),
    Issue(2, "Typo in README", State.CLOSED, Priority.LOW, "bob", "n/a", date(2024, 2, 1)),
    Issue(3, "Slow search", State.OPEN, Priority.MEDIUM, None, "n/a", date(2024, 3, 15)),
    Issue(4, "Crash when saving", State.CLOSED, Priority.HIGH, "ana", "n/a", date(2024, 4, 2)),
]


def main() -> None:
    issues = filters_for(Issue)
    print(issues.schema.describe(), end="\n\n")

    for query in [
        "is:open crash",  # an attribute plus a search word
        "is:open -by:ana",  # an issue with no owner is still "not ana"
        "priority:>=medium opened:2024-02-01..2024-04-30",
        "(is:closed OR priority:high) by:ana",
        '"slow search"',  # a quoted phrase is one search text
    ]:
        print(f"{query:<50} {[i.number for i in issues.apply(ISSUES, query)]}")

    print()
    for bad in ["lable:bug", "priority:urgent", "by:>ana", "(is:open", "internal_notes:x"]:
        try:
            issues.apply(ISSUES, bad)
        except QueryError as error:  # one error type for every bad query
            print(f"{bad:<18} -> {error}")


if __name__ == "__main__":
    main()
