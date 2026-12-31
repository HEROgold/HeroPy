"""Editing of Google-style docstrings."""

from __future__ import annotations

import inspect
import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from herogold.annotations._metadata import Metadata

_HEADINGS = {
    "Args": ("Args:", "Arguments:", "Parameters:"),
    "Returns": ("Returns:",),
    "Raises": ("Raises:",),
}
_INDENT = "    "


def _indent_of(line: str) -> int:
    return len(line) - len(line.lstrip())


def _clean(description: str) -> str:
    """Drop indentation and trailing spaces, which would not survive a second merge."""
    return "\n".join(line.rstrip() for line in inspect.cleandoc(description).strip().splitlines())


def _flat(text: str) -> str:
    return " ".join(text.split())


class GoogleDocstring:
    """A dedented Google-style docstring that entries can be added to.

    Adding an entry that is already there changes nothing.
    """

    def __init__(self, text: str) -> None:
        """Split ``text``, which must already be dedented, into lines."""
        self._lines = text.rstrip().splitlines()

    def __str__(self) -> str:
        """Return the docstring text."""
        return "\n".join(self._lines)

    def merge(self, metadata: Metadata) -> str:
        """Add everything in ``metadata`` and return the new text."""
        for name, description in metadata.params.items():
            self.add_argument(name, _clean(description))
        if returns := _clean(metadata.returns):
            self.add_return(returns)
        for name, description in metadata.raises:
            self.add_raise(name, _clean(description))
        return str(self)

    def add_argument(self, name: str, description: str) -> None:
        """Document a parameter, under its existing entry when it has one."""
        start, end = self._section("Args")
        entry = re.compile(rf"\*{{0,2}}{re.escape(name)}\s*(\(.*\))?\s*:")
        for first, last in self._entries(start, end):
            if not entry.match(self._lines[first].lstrip()):
                continue
            if _flat(description) not in _flat("\n".join(self._lines[first:last])):
                indent = " " * _indent_of(self._lines[first]) + _INDENT
                self._lines[last:last] = [indent + line for line in description.splitlines()]
            return
        self._append(start, end, f"{name}: {description}")

    def add_return(self, description: str) -> None:
        """Document the return value, continuing the existing text when there is one."""
        start, end = self._section("Returns")
        entry = self.return_entry(description)
        body = self._lines[start:end]
        if not body:
            self._append(start, end, entry)
        elif _flat(description) not in _flat("\n".join(body)):
            # Deeper than the first line, so the text stays one return value.
            indent = " " * _indent_of(body[0]) + _INDENT
            self._lines[end:end] = [indent + line for line in description.splitlines()]

    def add_raise(self, name: str, description: str) -> None:
        """Document an exception. One exception can have several entries."""
        start, end = self._section("Raises")
        for first, last in self._entries(start, end):
            head, _, rest = "\n".join(self._lines[first:last]).strip().partition(":")
            if head == name and _flat(description) in _flat(rest):
                return
        self._append(start, end, f"{name}: {description}")

    def return_entry(self, description: str) -> str:
        """Format the first line of a new ``Returns:`` section."""
        return description

    def _section(self, heading: str) -> tuple[int, int]:
        """Return the line range of a section's body, adding an empty section when it is missing."""
        for number, line in enumerate(self._lines):
            if line.rstrip() in _HEADINGS[heading]:
                end = number + 1
                for following in range(number + 1, len(self._lines)):
                    if not self._lines[following].strip():
                        continue
                    if not _indent_of(self._lines[following]):
                        break
                    end = following + 1
                return number + 1, end
        if self._lines:
            self._lines.append("")
        self._lines.append(f"{heading}:")
        return len(self._lines), len(self._lines)

    def _entries(self, start: int, end: int) -> list[tuple[int, int]]:
        """Return the line range of each entry in a section body."""
        if start == end:
            return []
        indent = _indent_of(self._lines[start])
        firsts = [
            number for number in range(start, end) if self._lines[number].strip() and _indent_of(self._lines[number]) <= indent
        ]
        entries = []
        for first, following in zip(firsts, [*firsts[1:], end], strict=True):
            last = following
            while not self._lines[last - 1].strip():
                last -= 1
            entries.append((first, last))
        return entries

    def _append(self, start: int, end: int, entry: str) -> None:
        indent = " " * _indent_of(self._lines[start]) if start < end else _INDENT
        first, *rest = entry.splitlines()
        self._lines[end:end] = [(indent + first).rstrip(), *(indent + _INDENT + line for line in rest)]
