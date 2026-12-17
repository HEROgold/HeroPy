"""The byte budget of custom data, and edits inside it, without the API layer."""

from __future__ import annotations

import copy
import gc
import pickle
from typing import TYPE_CHECKING, Any, ClassVar

import pytest
from sqlmodel import SQLModel, create_engine

from herogold.orm import BaseModel, bound, orm_session
from herogold.orm.core.custom_data import CustomData
from herogold.orm.custom_data import OutOfSpaceError

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path


class BudgetItem(BaseModel, table=True):
    custom_data_size_limit: ClassVar[int] = 100


class RoomyItem(BaseModel, table=True):
    custom_data_size_limit: ClassVar[int] = 100_000


BIG = {"text": "x" * 200}


@pytest.fixture(autouse=True)
def _database(tmp_path: Path) -> Iterator[None]:
    engine = create_engine(f"sqlite:///{tmp_path}/budget.db")
    names = ("budgetitem", "roomyitem", "customdata", "budgetitem_custom_data", "roomyitem_custom_data")
    SQLModel.metadata.create_all(engine, tables=[SQLModel.metadata.tables[name] for name in names])
    with bound(engine):
        yield
    engine.dispose()


def make(data: dict[str, Any], model: type[BaseModel] = BudgetItem) -> None:
    """Save the first item of ``model`` with ``data`` linked to it."""
    item = model()
    item.add()
    item.custom_data = CustomData(data=data)


def stored() -> dict[str, Any] | None:
    """Return the custom data of the first item as the database holds it."""
    found = BudgetItem.get(1).custom_data
    return None if found is None else found.data


def test_assigning_too_much_writes_nothing() -> None:
    make({"a": 1})
    item = BudgetItem.get(1)

    with orm_session():
        with pytest.raises(OutOfSpaceError):
            item.custom_data = CustomData(data=BIG)
        BudgetItem().add()  # the scope is still usable, because nothing was sent

    assert stored() == {"a": 1}
    assert CustomData.count() == 1
    assert BudgetItem.count() == 2


@pytest.mark.parametrize(
    "edit",
    [lambda row: setattr(row, "data", BIG), lambda row: row.data.update(BIG), lambda row: row.data["n"].update(BIG)],
)
def test_changing_the_data_later_is_checked_when_it_is_saved(edit: Callable[[CustomData], None]) -> None:
    make({"n": {"a": 1}})

    with pytest.raises(OutOfSpaceError), orm_session():  # noqa: PT012  # the scope raises when it commits
        item = BudgetItem.get(1)
        edit(item.custom_data)

    assert stored() == {"n": {"a": 1}}


def test_a_detached_row_is_checked_too() -> None:
    make({"a": 1})
    data = BudgetItem.get(1).custom_data
    data.data["b"] = 2
    data.update()
    data.data["c"] = BIG

    with pytest.raises(OutOfSpaceError):
        data.update()

    assert stored() == {"a": 1, "b": 2}


def test_the_budget_is_the_owners() -> None:
    make(BIG, RoomyItem)

    with orm_session():
        item = RoomyItem.get(1)
        item.custom_data.data["more"] = BIG

    assert RoomyItem.get(1).custom_data.data == {**BIG, "more": BIG}


def test_data_over_the_budget_can_still_be_read_and_made_smaller() -> None:
    make({"a": 1})
    with orm_session():
        CustomData.get(1).data = BIG  # a row read without its owner has no budget

    assert stored() == BIG
    with orm_session():
        item = BudgetItem.get(1)
        item.custom_data.data.clear()

    assert stored() == {}


def _join(data: dict[str, Any]) -> None:
    data |= {"b": 2}


def _repeat(data: dict[str, Any]) -> None:
    data["n"]["l"] *= 2


def _share(data: dict[str, Any]) -> None:
    data["other"] = data["n"]
    data["n"]["b"] = 2


@pytest.mark.parametrize(
    ("edit", "expected"),
    [
        (lambda d: d.update(b=2), {"n": {"l": [1, {"x": 1}]}, "b": 2}),
        (_join, {"n": {"l": [1, {"x": 1}]}, "b": 2}),
        (lambda d: d["n"].update(l=0), {"n": {"l": 0}}),
        (lambda d: d["n"].pop("l"), {"n": {}}),
        (lambda d: d["n"]["l"].append(2), {"n": {"l": [1, {"x": 1}, 2]}}),
        (lambda d: d["n"]["l"][1].update(x=2), {"n": {"l": [1, {"x": 2}]}}),
        (lambda d: d["n"].setdefault("t", []).append(1), {"n": {"l": [1, {"x": 1}], "t": [1]}}),
        (lambda d: [d.update(b={"c": 1}), d["b"].update(c=2)], {"n": {"l": [1, {"x": 1}]}, "b": {"c": 2}}),
        (_repeat, {"n": {"l": [1, {"x": 1}, 1, {"x": 1}]}}),
        (_share, {"n": {"l": [1, {"x": 1}], "b": 2}, "other": {"l": [1, {"x": 1}]}}),
    ],
)
def test_edits_at_any_depth_are_saved(edit: Callable[[dict[str, Any]], object], expected: dict[str, Any]) -> None:
    make({"n": {"l": [1, {"x": 1}]}})

    with orm_session():
        item = BudgetItem.get(1)
        data = item.custom_data.data
        gc.collect()
        edit(data)

    assert stored() == expected


def test_edits_right_after_an_assignment_are_saved() -> None:
    with orm_session() as scope:
        item = BudgetItem()
        item.add()
        item.custom_data = CustomData(data={"tags": []})
        item.custom_data.data["tags"].append(1)
        scope.flush()
        item.custom_data.data = {"tags": []}
        scope.flush()
        item.custom_data.data["tags"].append(2)

    assert stored() == {"tags": [2]}


def test_edits_after_a_flush_are_saved_again() -> None:
    make({"n": {"a": 0}})

    with orm_session() as scope:
        item = BudgetItem.get(1)
        for value in (1, 2):
            item.custom_data.data["n"]["a"] = value
            scope.flush()

    assert stored() == {"n": {"a": 2}}


@pytest.mark.parametrize("clone", [copy.deepcopy, lambda data: pickle.loads(pickle.dumps(data))])  # noqa: S301
def test_tracked_data_can_be_copied(clone: Callable[[object], object]) -> None:
    make({"n": {"l": [1]}})

    data = stored()

    assert clone(data) == data
    assert BudgetItem.get(1).custom_data.model_dump()["data"] == {"n": {"l": [1]}}
