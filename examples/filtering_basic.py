"""Basic filtering: one decorator, and every attribute can be queried.

Run with `uv run python -m examples.filtering_basic`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from herogold.filtering import filterable_all, filters_for


@filterable_all  # outermost, so it sees the finished dataclass
@dataclass
class Ticket:
    id: int
    title: str
    status: str
    opened: date


TICKETS = [
    Ticket(1, "Login fails", "open", date(2024, 1, 3)),
    Ticket(2, "Dark mode", "closed", date(2024, 2, 9)),
    Ticket(3, "Login page typo", "open", date(2024, 3, 21)),
]


def main() -> None:
    tickets = filters_for(Ticket)
    for query in [
        "status:open",  # equals, ignoring case
        "-status:open",  # a leading minus negates
        "id:2..3",  # a range includes both ends
        "opened:>=2024-02-01",  # comparison prefixes: > >= < <=
        "status:open opened:<2024-03-01",  # words side by side must all match
        "status:open,closed",  # a comma means either value
    ]:
        print(f"{query:<34} {[t.id for t in tickets.apply(TICKETS, query)]}")


if __name__ == "__main__":
    main()
