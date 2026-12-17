"""The CustomData table, which stores extra JSONB data for any model."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Self, override

from sqlalchemy import JSON, Column, event, inspect
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, Session

from herogold.orm.core.base_model import _BaseModel
from herogold.orm.core.tracked import TrackedDict
from herogold.orm.core.utils import Relationship
from herogold.orm.custom_data import OutOfSpaceError, size_limit_of, validate_size

if TYPE_CHECKING:
    from sqlalchemy import Connection
    from sqlalchemy.orm import Mapper

_LIMIT_KEY = "custom_data_size_limit"


class CustomData(_BaseModel, table=True):
    """Persisted extra-data table: a single JSONB blob per row.

    Every model links to (at most) one ``CustomData`` row through the inherited
    ``custom_data`` relationship. It is defined right after ``_BaseModel`` so it
    exists as a link target before any concrete model, and it is built *before*
    the ``custom_data`` relationship is attached to ``_BaseModel`` below, so it
    stays a leaf (no recursive self-link).
    """

    # JSONB on PostgreSQL, plain JSON elsewhere (e.g. the sqlite test engine).
    data: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(TrackedDict.as_mutable(JSON().with_variant(JSONB(), "postgresql"))),
    )

    @override
    def __setattr__(self, name: str, value: Any) -> None:
        """Track ``data`` before it is stored, because SQLModel stores the value it was given and not SQLAlchemy's copy."""
        if name == "data" and isinstance(value, dict):
            value = TrackedDict.coerce(name, value)
        super().__setattr__(name, value)

    @override
    def _create_record(self, session: Session) -> None:
        self.logger.debug("Creating record: %s", self, extra={"record": self})
        session.add(self)

    @override
    def _update_record(self, session: Session, entry: Self) -> None:
        entry.data = self.data
        session.add(entry)

    @override
    def _delete_record(self, session: Session) -> None:
        session.delete(self)


class CustomDataRelationship(Relationship[CustomData]):
    """The ``custom_data`` relationship, which holds the data to the byte budget of the row it belongs to."""

    def __init__(self) -> None:
        """Point at the ``CustomData`` table."""
        super().__init__(CustomData)

    @override
    def __get__(self, instance: Any, owner: type) -> Any:
        """Return the linked row and note the owner's budget on it, so a later change is checked when it is saved."""
        found = super().__get__(instance, owner)
        if isinstance(found, CustomData):
            inspect(found).info[_LIMIT_KEY] = size_limit_of(instance)
        return found

    @override
    def _replace_link(self, instance: Any, target: _BaseModel | None) -> None:
        if isinstance(target, CustomData):
            _check(target, size_limit_of(instance))
        super()._replace_link(instance, target)


def _check(row: CustomData, limit: int) -> None:
    """Raise :class:`OutOfSpaceError` when the data of ``row`` is over ``limit`` bytes."""
    if isinstance(error := validate_size(row.data, limit), OutOfSpaceError):
        raise error


def _check_before_update(_mapper: Mapper[Any], _connection: Connection, row: CustomData) -> None:
    """Check a changed row against the budget its owner noted on it. A row read without its owner has none."""
    limit = inspect(row).info.get(_LIMIT_KEY)
    if limit is not None:
        _check(row, limit)


event.listen(CustomData, "before_update", _check_before_update)
