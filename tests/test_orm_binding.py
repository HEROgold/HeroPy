from __future__ import annotations

import subprocess
import sys
from typing import TYPE_CHECKING

from sqlmodel import SQLModel, create_engine

from herogold.orm import BaseModel, bound

if TYPE_CHECKING:
    from pathlib import Path


class BoundItem(BaseModel, table=True):
    name: str = ""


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
