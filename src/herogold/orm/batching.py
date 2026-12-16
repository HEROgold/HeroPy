"""Send a session's changed rows of one model as one UPDATE."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import sqlalchemy as sa
from sqlalchemy import event
from sqlalchemy.orm.attributes import flag_modified

if TYPE_CHECKING:
    from sqlalchemy.orm import InstanceState, Mapper, Session

__all__ = ["batch_updates"]


def batch_updates(session: Session) -> None:
    """Make each flush of `session` send the changed rows of a model as one UPDATE.

    SQLAlchemy starts a new UPDATE whenever the next row changed other columns than the row before it. With this on,
    every changed row writes all the columns that any changed row of its model changed.

    That includes values the row did not change, as they were when it was loaded. A change that another transaction
    committed to such a column in the meantime is overwritten, so use this where one writer owns the rows.
    """
    event.listen(session, "before_flush", _write_same_columns)


def _write_same_columns(session: Session, _context: object, _instances: object) -> None:
    """Mark the columns that any changed row of a model changed as modified on all of its changed rows."""
    changed: dict[Mapper[Any], dict[InstanceState[Any], set[str]]] = {}
    for row in session.dirty:
        state = sa.inspect(row)
        keys = {
            attr.key
            for attr in state.mapper.column_attrs
            if state.attrs[attr.key].history.has_changes()
            and not any(getattr(column, "onupdate", None) for column in attr.columns)  # else no other row refreshes it
        }
        if keys:
            changed.setdefault(state.mapper, {})[state] = keys
    for rows in changed.values():
        union = set().union(*rows.values())
        for state, keys in rows.items():
            for key in (union - keys) & state.dict.keys():  # an unloaded column has no value to write
                flag_modified(state.obj(), key)
