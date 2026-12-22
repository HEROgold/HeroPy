from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
import sqlalchemy as sa
from sqlmodel import Session, select

from herogold.orm import Repository, batch_updates, count_statements
from herogold.orm.core.model import BaseModel

if TYPE_CHECKING:
    from collections.abc import Callable

_SEEDED_AT = datetime(2020, 1, 1, tzinfo=UTC)  # in the past: a coarse clock can give the seed and the update the same time


class BatchSale(BaseModel, table=True):
    title: str = ""
    percent: int = 0


def _assign_changed_columns(session: Session) -> None:
    for row in _rows(session):
        row.title = f"new{row.id}"
        if row.id % 2:
            row.percent = row.id


def _assign_every_column(session: Session) -> None:
    for row in _rows(session):
        row.title = f"new{row.id}"
        row.percent = row.id if row.id % 2 else row.percent


def _upsert(session: Session) -> None:
    Repository[BatchSale](session).upsert(BatchSale(id=i, title=f"new{i}", percent=i if i % 2 else 0) for i in range(1, 11))


@pytest.mark.parametrize("write", [_assign_changed_columns, _assign_every_column, _upsert])
def test_rows_that_changed_different_columns_share_one_update(session: Session, write: Callable[[Session], None]) -> None:
    _seed(session, 10)
    batch_updates(session)

    with count_statements(session.get_bind()) as counter:
        write(session)
        session.commit()

    assert _updates(counter.statements) == 1
    assert [(row.title, row.percent) for row in _rows(session)] == [(f"new{i}", i if i % 2 else 0) for i in range(1, 11)]


def test_an_unchanged_row_is_not_written(session: Session) -> None:
    _seed(session, 3)
    batch_updates(session)
    before = [row.updated_at for row in _rows(session)]

    rows = _rows(session)
    rows[0].title = "new"
    rows[1].percent = 5
    rows[2].title = rows[2].title
    session.commit()

    after = [row.updated_at for row in _rows(session)]
    assert [old != new for old, new in zip(before, after, strict=True)] == [True, True, False]


def test_a_hand_set_updated_at_does_not_freeze_it_on_other_rows(session: Session) -> None:
    _seed(session, 2)
    batch_updates(session)
    first, second = _rows(session)
    before = second.updated_at

    first.updated_at = before.replace(year=2000)
    first.percent = 1
    second.title = "new"
    session.commit()

    assert second.updated_at > before


def test_an_unloaded_column_is_left_alone(session: Session) -> None:
    _seed(session, 2)
    batch_updates(session)
    first, second = _rows(session)
    session.execute(sa.update(BatchSale).values(percent=7).execution_options(synchronize_session=False))
    session.expire(second, ["percent"])

    first.percent = 1
    second.title = "new"
    session.commit()

    assert [row.percent for row in _rows(session)] == [1, 7]


def _seed(session: Session, total: int) -> None:
    session.add_all(BatchSale(id=i, updated_at=_SEEDED_AT) for i in range(1, total + 1))
    session.commit()


def _rows(session: Session) -> list[BatchSale]:
    return list(session.exec(select(BatchSale).order_by(BatchSale.id)).all())


def _updates(statements: list[str]) -> int:
    return sum(statement.lstrip().upper().startswith("UPDATE") for statement in statements)
