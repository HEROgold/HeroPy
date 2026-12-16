from __future__ import annotations

import subprocess
import sys
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
from sqlmodel import Session, SQLModel, create_engine

from herogold.orm import BaseModel, bound
from herogold.orm.core.custom_data import CustomData
from herogold.orm.core.model import Actions, DataModel

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


class BoundItem(BaseModel, table=True):
    name: str = ""


class BoundHistory(DataModel, table=True):
    name: str = ""


ROWS = [
    lambda: BoundItem(name="a"),
    lambda: BoundHistory(id=1, timestamp=datetime.now(UTC), action=Actions.CREATE),
    lambda: CustomData(data={"a": 1}),
]


def test_importing_the_models_writes_no_config_file(tmp_path: Path) -> None:
    code = "from herogold.orm import BaseModel, User, bind, configure"

    subprocess.run([sys.executable, "-c", code], cwd=tmp_path, check=True)  # noqa: S603

    assert list(tmp_path.iterdir()) == []


def test_models_use_the_bound_engine(tmp_path: Path) -> None:
    first, second = (create_engine(f"sqlite:///{tmp_path / name}") for name in ("first.db", "second.db"))
    for engine in (first, second):
        SQLModel.metadata.create_all(engine, tables=[BoundItem.__table__])

    with bound(first):
        BoundItem(name="a").add()
        with bound(second):
            assert BoundItem.get_all() == []
        assert [item.name for item in BoundItem.get_all()] == ["a"]

    for engine in (first, second):
        assert engine.pool.checkedout() == 0
        engine.dispose()


def test_an_assigned_session_wins_over_the_bound_engine(session: object, tmp_path: Path) -> None:
    with bound(create_engine(f"sqlite:///{tmp_path}/other.db")):
        assert BoundItem.session is session


@pytest.mark.parametrize("make", ROWS)
def test_a_write_flushes_the_callers_session_without_committing(tmp_path: Path, make: Callable[[], BaseModel]) -> None:
    engine = create_engine(f"sqlite:///{tmp_path}/caller.db")
    SQLModel.metadata.create_all(engine)
    row = make()

    with Session(engine) as session:
        for write in (row.update, row.update, row.delete):  # the first update creates the row
            write(session)
            assert session.in_transaction()
            assert not session.new
            assert not session.dirty
        session.rollback()

    with Session(engine) as session:
        assert type(row).get_all(session) == []
    engine.dispose()


def test_a_write_without_a_session_is_committed(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path}/own.db")
    SQLModel.metadata.create_all(engine)

    with bound(engine):
        item = BoundItem(name="a")
        item.add()
        item.delete()

    with Session(engine) as session:
        assert BoundItem.get(1, session).deleted_at is not None
    engine.dispose()
