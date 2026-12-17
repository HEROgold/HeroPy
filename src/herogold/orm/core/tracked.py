"""JSON values that tell SQLAlchemy when they change, at any depth.

SQLAlchemy's own ``MutableDict`` notices a change to the dict itself, and misses one in a dict or list inside it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Self, override

from sqlalchemy.ext.mutable import MutableDict, MutableList

if TYPE_CHECKING:
    from collections.abc import Iterable


class TrackedDict(MutableDict[str, Any]):
    """A dict that reports changes to itself and to the dicts and lists inside it."""

    _outer: TrackedDict | TrackedList | None = None

    def __init__(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401
        """Take the arguments of ``dict``."""
        super().__init__(*args, **kwargs)
        self._track_values()

    @override
    def changed(self) -> None:
        self._track_values()
        super().changed()
        if self._outer is not None:
            self._outer.changed()

    @override
    def setdefault(self, key: str, value: Any = None) -> Any:
        super().setdefault(key, value)
        return self[key]  # the tracked copy of ``value``

    @override
    def __ior__(self, other: Any) -> Self:  # SQLAlchemy 2.0 does not track it
        self.update(other)
        return self

    def _track_values(self) -> None:
        for key, value in _untracked(self, self.items()):
            dict.__setitem__(self, key, value)


class TrackedList(MutableList[Any]):
    """A list that reports changes to itself and to the dicts and lists inside it."""

    _outer: TrackedDict | TrackedList | None = None

    def __init__(self, *args: Any) -> None:  # noqa: ANN401
        """Take the arguments of ``list``."""
        super().__init__(*args)
        self._track_values()

    @override
    def changed(self) -> None:
        self._track_values()
        super().changed()
        if self._outer is not None:
            self._outer.changed()

    @override
    def __imul__(self, n: Any) -> Self:  # SQLAlchemy 2.0 does not track it
        self[:] = list(self) * n
        return self

    def _track_values(self) -> None:
        for index, value in _untracked(self, enumerate(self)):
            list.__setitem__(self, index, value)


def _untracked[K](outer: TrackedDict | TrackedList, items: Iterable[tuple[K, object]]) -> list[tuple[K, object]]:
    """Return a tracked copy, inside ``outer``, of each dict and list in ``items`` that does not report to ``outer`` yet."""
    copies: list[tuple[K, object]] = []
    seen: set[int] = set()
    for key, value in items:
        if not isinstance(value, dict | list):
            continue
        if isinstance(value, TrackedDict | TrackedList) and value._outer is outer and id(value) not in seen:  # noqa: SLF001  # this module's types
            seen.add(id(value))
            continue
        tracked = TrackedDict(value) if isinstance(value, dict) else TrackedList(value)
        tracked._outer = outer  # noqa: SLF001  # this module's types
        copies.append((key, tracked))
    return copies
