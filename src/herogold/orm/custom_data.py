"""Helpers for the ``CustomData`` extra-data table.

The persisted ``CustomData`` table itself lives in :mod:`herogold.orm.core.custom_data`;
this module only holds the size-limit helpers so they can be imported without a
circular dependency.
"""
from __future__ import annotations

import json

from herogold.errors import HerogoldError, with_known_exception

DEFAULT_SIZE_LIMIT = 1024 * 10
"""Default byte budget for a model's custom data (the old descriptor default)."""


class OutOfSpaceError(HerogoldError, ValueError):
    """Raised when the custom data exceeds the size limit."""

    def __init__(self, size: int, limit: int) -> None:
        """Initialize the OutOfSpaceError with the size and limit."""
        super().__init__(f"Custom data of size {size} exceeds limit of {limit} bytes.")


def size_limit_of(owner: object) -> int:
    """Return the byte budget of ``owner``'s custom data: its ``custom_data_size_limit``, or the default."""
    return getattr(owner, "custom_data_size_limit", DEFAULT_SIZE_LIMIT)


@with_known_exception(OutOfSpaceError)
def validate_size(item: object, size_limit: int = DEFAULT_SIZE_LIMIT) -> None:
    """Validate that the custom data, serialised as JSON, does not exceed the limit in bytes.

    Returns an :class:`OutOfSpaceError` instead of raising it (see
    :func:`herogold.errors.with_known_exception`); callers must inspect the
    return value and decide how to react to an overflow.
    """
    size = len(json.dumps(item))  # escapes non-ASCII, so one character is one byte
    if size > size_limit:
        raise OutOfSpaceError(size, size_limit)
