"""Each create, update and delete of `APIModel` is one transaction."""

from __future__ import annotations

__lazy_modules__ = ["fastapi"]

from typing import TYPE_CHECKING, ClassVar

import pytest
from fastapi import APIRouter, HTTPException
from sqlalchemy import event
from sqlalchemy.exc import IntegrityError
from sqlmodel import Field, SQLModel, create_engine

from herogold.orm import BaseModel, bound
from herogold.orm.core.api_model import APIModel
from herogold.orm.core.custom_data import CustomData

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


class ApiCrate(BaseModel, table=True):
    custom_data_size_limit: ClassVar[int] = 64
    name: str = Field(unique=True)


@pytest.fixture
def commits(tmp_path: Path) -> Iterator[list[object]]:
    """Bind a database and return a list that grows by one for each commit."""
    engine = create_engine(f"sqlite:///{tmp_path}/api.db")
    names = ("apicrate", "customdata", "apicrate_custom_data")
    SQLModel.metadata.create_all(engine, tables=[SQLModel.metadata.tables[name] for name in names])
    seen: list[object] = []
    event.listen(engine, "commit", seen.append)
    with bound(engine):
        yield seen
    engine.dispose()


@pytest.fixture
def api() -> APIModel[ApiCrate]:
    return APIModel(ApiCrate, APIRouter())


def test_each_write_commits_once(api: APIModel[ApiCrate], commits: list[object]) -> None:
    crate = api.create(ApiCrate(name="a"), {"n": 1})
    assert len(commits) == 1
    assert (crate.id, crate.name) == (1, "a")

    commits.clear()
    api.update(ApiCrate(id=1, name="b"), {"n": 2})
    assert len(commits) == 1
    assert (ApiCrate.get(1).name, ApiCrate.get(1).custom_data.data) == ("b", {"n": 2})

    commits.clear()
    api.delete(1)
    assert len(commits) == 1
    assert ApiCrate.get(1).deleted_at is not None


@pytest.mark.usefixtures("commits")
def test_create_with_too_much_custom_data_leaves_nothing(api: APIModel[ApiCrate]) -> None:
    with pytest.raises(HTTPException) as caught:
        api.create(ApiCrate(name="a"), {"text": "x" * 100})

    assert caught.value.status_code == 413
    assert ApiCrate.get_all() == []


@pytest.mark.usefixtures("commits")
def test_a_failed_update_keeps_the_old_custom_data(api: APIModel[ApiCrate]) -> None:
    api.create(ApiCrate(name="a"), {"n": 1})
    api.create(ApiCrate(name="b"))

    with pytest.raises(IntegrityError):
        api.update(ApiCrate(id=1, name="b"), {"n": 2})  # the name is taken

    assert ApiCrate.get(1).custom_data.data == {"n": 1}
    assert CustomData.count() == 1
