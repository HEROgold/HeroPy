from __future__ import annotations

from typing import TYPE_CHECKING, assert_type

import pytest
from sqlalchemy import BigInteger, StaticPool
from sqlalchemy.ext.compiler import compiles
from sqlmodel import Session, SQLModel, create_engine, select

import herogold.orm
from herogold.orm.core.model import BaseModel
from herogold.orm.core.utils import SELF, Relationship, SelfRelationship, get_foreign_key
from herogold.orm.scopes import orm_session
from herogold.orm.testing import assert_statements

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator



# Association tables require real tables, so every model here is table=True.
class Other(BaseModel, table=True):
    name: str = "o"


class HasRel(BaseModel, table=True):
    other = Relationship(Other)


class HasOpt(BaseModel, table=True):
    other = Relationship(Other, optional=True)


class Tree(BaseModel, table=True):
    parent = SelfRelationship()


class Node(BaseModel, table=True):
    parent = Relationship(SELF, optional=True)


@compiles(BigInteger, "sqlite")
def _bigint_as_integer_on_sqlite(type_, compiler, **kw) -> str:
    return "INTEGER"

@pytest.fixture
def session() -> Iterator[Session]:
    engine = create_engine(url="sqlite:///:memory:", poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    with orm_session(engine) as sess:  # model calls without a session join this scope
        yield sess
        sess.rollback()
    engine.dispose()


def test_class_access_returns_target() -> None:
    assert HasRel.other is Other
    assert HasOpt.other is Other
    assert Node.parent is Node  # SELF resolves to the owner


def test_link_tables_registered() -> None:
    assert "hasrel_other" in SQLModel.metadata.tables
    assert "node_parent" in SQLModel.metadata.tables
    # the owner table gains no relationship column
    assert "other" not in {c.name for c in HasRel.__table__.columns}


def test_set_and_get(session: Session) -> None:
    o = Other(name="target")
    o.add()
    h = HasRel()
    h.add()
    h.other = o
    assert h.other is not None
    assert h.other.id == o.id


def test_reassign_replaces_single_link(session: Session) -> None:
    o1, o2 = Other(name="one"), Other(name="two")
    o1.add()
    o2.add()
    h = HasRel()
    h.add()
    h.other = o1
    h.other = o2  # UNIQUE(owner) means the single link is replaced
    assert h.other is not None
    assert h.other.id == o2.id


def test_optional_returns_none_when_unset(session: Session) -> None:
    h = HasOpt()
    h.add()
    assert h.other is None


def test_self_referential(session: Session) -> None:
    parent = Node()
    parent.add()
    child = Node()
    child.add()
    assert child.parent is None
    child.parent = parent
    assert child.parent is not None
    assert child.parent.id == parent.id


def test_rows_of_one_query_share_the_read(session: Session) -> None:
    for name in ("a", "b", "c"):
        owner = HasRel()
        owner.add()
        owner.other = Other(name=name)
    session.commit()
    session.expunge_all()  # rows that are still held are not loaded again, so they would not share the read
    owners = session.exec(select(HasRel).order_by(HasRel.id)).all()

    with assert_statements(session.get_bind(), 1):
        assert [owner.other.name for owner in owners] == ["a", "b", "c"]


@pytest.mark.parametrize("unlink", [lambda owner: setattr(owner, "other", None), lambda owner: delattr(owner, "other")])
def test_unlink_keeps_the_target(session: Session, unlink: Callable[[HasRel], None]) -> None:
    owner = HasRel()
    owner.add()
    owner.other = Other()

    unlink(owner)

    assert owner.other is None
    session.expire_all()
    assert owner.other is None
    assert Other.count() == 1


def test_a_write_stays_in_the_callers_transaction(session: Session) -> None:
    owner = HasRel()
    owner.add()
    session.commit()

    owner.other = Other()
    session.rollback()

    assert owner.other is None
    assert Other.count() == 0


def test_a_soft_deleted_target_reads_as_none(session: Session) -> None:
    owner = HasRel()
    owner.add()
    owner.other = Other()
    owner.other.delete()
    session.commit()

    assert owner.other is None


def test_a_detached_target_the_session_already_holds(session: Session) -> None:
    Other(name="one").add()
    detached = Other.get(1)
    session.expunge(detached)
    held = Other.get(1)
    owner = HasRel()
    owner.add()

    owner.other = detached

    assert owner.other is held


def test_foreign_key_helper_accepts_generic() -> None:
    assert get_foreign_key(Other, "id") == "other.id"


@compiles(BigInteger, "sqlite")
def _bigint_as_integer_on_sqlite(type_, compiler, **kw) -> str:
    return "INTEGER"


def test_self_relationship_is_typed_as_owner(session: Session) -> None:
    root = Tree()
    root.add()
    leaf = Tree()
    leaf.add()
    leaf.parent = root

    parent = leaf.parent
    assert_type(parent, Tree | None)
    assert_type(Tree.parent, type[Tree])
    assert parent is not None
    assert parent.id == root.id


def test_explicit_target_is_typed_as_target(session: Session) -> None:
    owner = HasRel()
    owner.add()
    assert_type(owner.other, Other | None)


@pytest.mark.parametrize("name", herogold.orm.__all__)
def test_orm_lazy_exports_resolve(name: str) -> None:
    assert getattr(herogold.orm, name) is not None
