"""Which session a model call uses: the passed one, the row's own, the open scope's, or one opened for the call."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError, PendingRollbackError
from sqlalchemy.orm import Session as PlainSession
from sqlmodel import Field, Session, SQLModel, create_engine, select

from herogold.orm import BaseModel, NoEngineBoundError, Relationship, assert_statements, bound, orm_session
from herogold.orm.core.custom_data import CustomData

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from sqlalchemy import Engine


class CallLabel(BaseModel, table=True):
    name: str = ""


class CallSale(BaseModel, table=True):
    name: str = Field(unique=True)
    note: str | None = None
    label = Relationship(CallLabel)


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    engine = create_engine(f"sqlite:///{tmp_path}/calls.db")
    names = ("callsale", "calllabel", "customdata", "callsale_label", "callsale_custom_data")
    SQLModel.metadata.create_all(engine, tables=[SQLModel.metadata.tables[name] for name in names])
    with bound(engine):
        yield engine
    assert engine.pool.checkedout() == 0
    engine.dispose()


def saved(engine: Engine) -> dict[str, str | None]:
    """Return what another connection sees: the name and note of each committed sale."""
    with Session(engine) as session:
        return {sale.name: sale.note for sale in session.exec(select(CallSale).order_by(CallSale.id))}


# 1. the session passed to the call


def test_a_passed_session_wins_over_the_scope(engine: Engine) -> None:
    with Session(engine) as mine, orm_session():
        sale = CallSale(name="apple")
        sale.add(mine)
        assert inspect(sale).session is mine
        assert saved(engine) == {}


# 2. the session the row is in


@pytest.mark.parametrize("session_type", [Session, PlainSession])
def test_a_loaded_row_writes_to_its_own_session(engine: Engine, session_type: type[Session]) -> None:
    CallSale(name="apple").add()

    with session_type(engine) as mine:
        sale = mine.scalars(select(CallSale)).one()
        sale.note = "new"
        sale.update()
        assert saved(engine) == {"apple": None}
        mine.commit()

    assert saved(engine) == {"apple": "new"}


def test_a_loaded_row_wins_over_the_scope(engine: Engine) -> None:
    CallSale(name="apple").add()

    with Session(engine) as mine:
        sale = CallSale.get(1, mine)
        with orm_session():
            sale.delete()
        assert sale.deleted_at is not None
        mine.rollback()

    assert CallSale.get(1).deleted_at is None


# 3. the open scope


def test_calls_join_the_open_scope(engine: Engine) -> None:
    with orm_session() as scope:
        CallSale(name="apple").add()
        assert inspect(CallSale.get(1)).session is scope
        assert [sale.name for sale in CallSale.get_all()] == ["apple"]
        assert CallSale.count() == 1
        assert saved(engine) == {}

    assert saved(engine) == {"apple": None}


def test_a_failed_scope_undoes_the_calls_in_it(engine: Engine) -> None:
    def fail() -> None:
        CallSale(name="apple").add()
        raise ValueError

    with pytest.raises(ValueError), orm_session():  # noqa: PT011
        fail()

    assert saved(engine) == {}


def test_a_caught_write_error_still_fails_the_scope(engine: Engine) -> None:
    with pytest.raises(PendingRollbackError), orm_session():  # noqa: PT012  # the scope raises when it ends
        CallSale(name="apple").add()
        with pytest.raises(IntegrityError):
            CallSale(name="apple").add()

    assert saved(engine) == {}


def test_a_nested_scope_undoes_only_the_failed_write(engine: Engine) -> None:
    with orm_session():
        CallSale(name="apple").add()
        with pytest.raises(IntegrityError), orm_session():
            CallSale(name="apple").add()
        CallSale(name="pear").add()

    assert list(saved(engine)) == ["apple", "pear"]


def test_another_thread_does_not_join_the_scope(engine: Engine) -> None:
    counts: list[int] = []
    CallSale(name="apple").add()

    with orm_session() as scope:
        thread = threading.Thread(target=lambda: counts.append(CallSale.count()))
        thread.start()
        thread.join()
        assert not scope.in_transaction()

    assert counts == [1]


# 4. a session for this call


def test_a_call_commits_and_closes_its_own_session(engine: Engine) -> None:
    sale = CallSale(name="apple")
    sale.add()

    assert saved(engine) == {"apple": None}
    assert inspect(sale).session is None
    assert (sale.id, sale.name) == (1, "apple")
    assert engine.pool.checkedout() == 0


def test_a_failed_call_does_not_affect_the_next_one(engine: Engine) -> None:
    CallSale(name="apple").add()
    with pytest.raises(IntegrityError):
        CallSale(name="apple").add()

    CallSale(name="pear").add()

    assert list(saved(engine)) == ["apple", "pear"]


@pytest.mark.parametrize(
    "call",
    [lambda: CallSale(name="a").add(), lambda: CallSale.get(1), CallSale.get_all, CallSale.count],
)
def test_a_call_without_any_engine_raises(call: Callable[[], object]) -> None:
    with bound(None), pytest.raises(NoEngineBoundError):
        call()


# rows whose session has closed


def test_update_saves_only_what_changed_on_a_detached_row(engine: Engine) -> None:
    CallSale(name="apple", note="old").add()
    mine, theirs = CallSale.get(1), CallSale.get(1)

    theirs.name = "pear"
    theirs.update()
    mine.note = None
    mine.update()

    assert saved(engine) == {"pear": None}


def test_update_of_a_hand_made_row_keeps_fields_that_are_none(engine: Engine) -> None:
    CallSale(name="apple", note="old").add()

    CallSale(id=1, name="pear").update()

    assert saved(engine) == {"pear": "old"}


def test_update_of_a_detached_row_the_scope_has_loaded(engine: Engine) -> None:
    CallSale(name="apple", note="old").add()
    detached = CallSale.get(1)

    with orm_session():
        loaded = CallSale.get(1)
        loaded.name = "pear"
        detached.note = None
        detached.update()
        assert (loaded.name, loaded.note) == ("pear", None)

    assert saved(engine) == {"pear": None}


def test_delete_marks_a_detached_row(engine: Engine) -> None:
    CallSale(name="apple").add()
    sale = CallSale.get(1)

    sale.delete()

    assert sale.deleted_at is not None


def test_detached_rows_load_custom_data_in_one_query(engine: Engine) -> None:
    for name in ("apple", "pear", "fig"):
        sale = CallSale(name=name)
        sale.add()
        sale.custom_data = CustomData(data={"name": name})
    sales = CallSale.get_all()

    with assert_statements(engine, 1):
        assert [sale.custom_data.data["name"] for sale in sales] == ["apple", "pear", "fig"]


def test_a_relationship_write_on_a_detached_row_is_committed(engine: Engine) -> None:
    sale = CallSale(name="apple")
    sale.add()

    sale.label = CallLabel(name="fruit")
    sale.custom_data = CustomData(data={"a": 1})

    with Session(engine) as session:
        again = CallSale.get(1, session)
        assert again.label is not None
        assert again.label.name == "fruit"
        assert again.custom_data.data == {"a": 1}


def test_a_relationship_write_joins_the_scope(engine: Engine) -> None:
    sale = CallSale(name="apple")
    sale.add()

    with orm_session() as scope:
        sale.label = CallLabel(name="fruit")
        scope.rollback()

    assert CallLabel.count() == 0
    assert CallSale.get(1).label is None


# results


def test_from_returns_rows_that_outlive_the_session(engine: Engine) -> None:
    CallSale(name="apple").add()
    CallSale(name="pear").add()

    assert CallSale.from_(CallSale.name, "pear").one().name == "pear"
    assert CallSale.from_(CallSale.name, "fig").first() is None


def test_count_asks_the_database_each_time(engine: Engine) -> None:
    CallSale(name="apple").add()
    assert CallSale.count() == 1

    with Session(engine) as session:
        session.add(CallSale(name="pear"))
        assert CallSale.count(session) == 2
        session.commit()

    assert CallSale.count() == 2
