"""Base model class for all models."""
from __future__ import annotations

import inspect
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any, ClassVar, Self, Unpack, override

from sqlalchemy import BigInteger, ScalarResult, func
from sqlalchemy import inspect as sa_inspect
from sqlmodel import Field, Session, Table, col, select
from sqlmodel import SQLModel as BaseSQLModel

from herogold.log import LoggerMixin
from herogold.orm.core.utils import ModelMeta, Relationship
from herogold.orm.scopes import reading, writing
from herogold.typing.check import contains_sub_type
from herogold.typing.classproperty import classproperty

from .errors import AlreadyExistsError, NotFoundError

if TYPE_CHECKING:
    import logging
    from collections.abc import Iterator, Sequence

    from pydantic import ConfigDict
    from sqlalchemy import ColumnElement
    from sqlalchemy.orm import Mapped
    from sqlmodel.sql.expression import SelectOfScalar

    from herogold.orm.core.custom_data import CustomData


models: set[type[_BaseModel]] = set()

class ModelLogger(LoggerMixin):
    """Polymorphic logger for model, on cls level methods.

    Avoids the issue of cls.logger raising AttributeError, property has no attribute `xxx`
    """

class _BaseModel(BaseSQLModel, ABC, metaclass=ModelMeta):
    """Base model class for all models."""

    # ignore the Relationship descriptors so pydantic/sqlmodel treat them as
    # non-fields (they carry no column annotation).
    model_config = {"ignored_types": (Relationship,)}  # ty:ignore[invalid-assignment]

    id: int | None = Field(
        default=None,
        sa_type=BigInteger,
        primary_key=True,
        unique=True,
        nullable=False,
        sa_column_kwargs={"autoincrement": True},
    )

    if TYPE_CHECKING:
        # pyrefly: ignore [bad-assignment, bad-dataclass-descriptor]
        custom_data: Relationship[CustomData] = None  # ty: ignore[invalid-assignment]
        # ``custom_data`` (a Relationship to the CustomData table) is attached below,
        # after CustomData is defined, because it targets a subclass of this class.
        __table__: ClassVar[Table]
        # __table__ is a normally hidden attribute.
        # For type completeness, we're adding it here.

    query: ClassVar[SelectOfScalar[Self]]
    """Default query for the model, may be overridden by subclasses."""
    natural_key: ClassVar[tuple[str, ...]] = ()
    """Field names that identify a row apart from `id`, used by `Repository.upsert`."""
    logger: ClassVar[logging.Logger] = ModelLogger().logger

    def __init_subclass__(cls, **kwargs: Unpack[ConfigDict]) -> None:
        """Register subclass in models set."""
        super().__init_subclass__(**kwargs)
        models.add(cls)

    def __getattr__(self, name: str) -> Any:  # noqa: ANN401
        """Explain a missing ``<name>_id`` that ``configure()`` would have generated."""
        try:
            return super().__getattr__(name)  # ty: ignore[missing-attribute]
        except AttributeError:
            from .configure import missing_column_hint  # noqa: PLC0415  # configure imports utils, which this module imports

            missing_column_hint(type(self), name)
            raise

    @override
    def __setattr__(self, name: str, value: Any) -> None:
        """Route ``Relationship``-backed attributes to the descriptor's ``__set__``.

        Pydantic's own ``__setattr__`` only special-cases ``property``/``cached_property``
        for non-field attributes; any other descriptor (like ``Relationship``) is rejected
        as an unknown field, so it has to be handled here before delegating.
        """
        descriptor = inspect.getattr_static(type(self), name, None)
        if isinstance(descriptor, Relationship):
            descriptor.__set__(self, value)
            return
        super().__setattr__(name, value)

    @property
    def relations(self) -> dict[str, type[_BaseModel]]:
        """Return a dict of related models and their values."""
        return {
            name: getattr(self, name)
            for name, info in self.__class__.model_fields.items()
            if isinstance(info.annotation, type) and issubclass(info.annotation, _BaseModel)
        }

    def add(self, session: Session | None = None) -> None:
        """Add a record to Database."""
        self.logger.debug("Adding record: %s", self, extra={"record": self})
        with writing(session, self) as writer:
            self._validate_existing_record(writer)
            self._create_record(writer)

    def update(self, session: Session | None = None) -> None:
        """Create or update a record in Database.

        If the record already exists (has an id), it will be updated.
        If the record does not exist (no id), it will be created.

        A row that was loaded from the database saves the fields you changed. A row you made yourself with an existing id
        saves the fields that are not None.
        """
        self.logger.debug("Record update requested: %s", self, extra={"record": self})
        with writing(session, self) as writer:
            row = self._attached_to(writer)
            if known := writer.scalars(
                select(self.__class__).where(self.__class__.id == self.id).with_for_update(),
            ).first():
                row._update_record(writer, known)  # noqa: SLF001  # the same class
            else:
                row._create_record(writer)  # noqa: SLF001  # the same class

    def delete(self, session: Session | None = None) -> None:
        """Delete a record from Database."""
        self.logger.debug("Deleting record: %s", self, extra={"record": self})
        if self.id is None:
            msg = f"Record with {self.__class__.__name__}.id={self.id} not found for deletion."
            raise NotFoundError(msg)
        with writing(session, self) as writer:
            self._attached_to(writer)._delete_record(writer)  # noqa: SLF001  # the same class

    @classmethod
    def default_criteria(cls) -> list[ColumnElement[bool]]:
        """Return the where criteria that `query` and `count` always apply.

        Returns a list so a subclass can extend it with `[*super().default_criteria(), ...]`.
        This base class applies none.
        """
        return []

    @classproperty
    def query(cls: type[Self]) -> SelectOfScalar[Self]:  # noqa: N805  # ty: ignore[invalid-type-form]
        """Return a default query for the model, filtered by `default_criteria`."""
        return select(cls).where(*cls.default_criteria())

    @classmethod
    def count(cls, session: Session | None = None) -> int:
        """Return the total count of records in the model."""
        with reading(session) as reader:
            return reader.scalars(select(func.count(col(cls.id))).where(*cls.default_criteria())).one()

    @classmethod
    def get(cls, id_: int, session: Session | None = None, *, with_for_update: bool = False) -> Self:
        """Get a record from Database."""
        cls.logger.debug("Getting record: %s", id_, extra={"id": id_})
        query = select(cls).where(cls.id == id_)
        if with_for_update:
            query = query.with_for_update()

        with reading(session) as reader:
            known = reader.scalars(query).first()
        if known:
            return known
        msg = f"Record with {cls.__name__}.id={id_} not found."
        raise NotFoundError(msg)

    @classmethod
    def get_all(cls, session: Session | None = None) -> Sequence[Self]:
        """Get all records from Database."""
        cls.logger.debug("Getting all records: %s", cls.__name__, extra={"class": cls.__name__})
        with reading(session) as reader:
            return reader.scalars(select(cls)).all()

    @classmethod
    def from_[T](cls, column: Mapped[T], value: T, session: Session | None = None) -> ScalarResult[Self]:
        """Get a record from Database by field and value."""
        cls.logger.debug(
            "Getting record from field: %s, %s == %s",
            cls,
            column,
            value,
            extra={"class": cls.__name__, "column": column, "value": value},
        )
        with reading(session) as reader:
            # freeze() loads every row now, so the result can be read after the session has closed
            return reader.execute(select(cls).where(column == value)).freeze()().scalars()  # ty: ignore[deprecated]

    def _validate_existing_record(self, session: Session) -> None:  # noqa: ARG002  # DataModel looks the record up
        """Check if a record of this item already exists."""
        if self.id is not None:
            msg = f"Record with {self.__class__.__name__}.id={self.id} already exists."
            raise AlreadyExistsError(msg)

    def _attached_to(self, session: Session) -> Self:
        """Return the row to write in ``session``: this one, put back in a session if the one it was loaded in has closed.

        A session holds each row once. If it already holds this row as another object, that object gets this one's
        changes and is returned.
        """
        state = sa_inspect(self)
        if not state.detached:
            return self
        held = session.identity_map.get(state.key)
        if held is None:
            session.add(self)
            return self
        for attribute in state.attrs:
            if attribute.history.has_changes():
                setattr(held, attribute.key, attribute.value)
        return held

    def _assignable_fields(self) -> Iterator[tuple[str, Any]]:
        """Yield ``(name, value)`` for every field whose value may be copied onto the stored record.

        Skips ``id``, fields without an annotation, and ``None`` values (so unset
        optional fields never overwrite stored data).
        """
        for name, info in type(self).model_fields.items():
            if name == "id":
                continue
            value = getattr(self, name)
            if info.annotation is None or value is None:
                continue
            if type(value) is info.annotation or contains_sub_type(info, info.annotation):
                yield name, value

    @abstractmethod
    def _update_record(self, session: Session, entry: Self) -> None:
        """Update the record in the database with the current instance's values.

        entry contains the current record in the database, and self contains the new values.
        """
    @abstractmethod
    def _create_record(self, session: Session) -> None:
        """Create the record in the database with the current instance's values."""
    @abstractmethod
    def _delete_record(self, session: Session) -> None:
        """Delete the record in the database with the current instance's values."""
