"""Module that helps setting up logging configurations."""

from __future__ import annotations

from logging import (
    CRITICAL,
    ERROR,
    INFO,
    WARNING,
    FileHandler,
    Handler,
    LogRecord,
    StreamHandler,
)
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar, TextIO, override

from herogold.ansi import Code, Foreground, Style, ansi, supports_ansi

from .formats import formatter

if TYPE_CHECKING:
    from collections.abc import Container
    from io import TextIOWrapper


class AnsiStreamHandler(StreamHandler[TextIO]):
    """A StreamHandler that colors records by level when its stream is a terminal that shows styles."""

    level_styles: ClassVar[tuple[tuple[int, Code], ...]] = (
        (CRITICAL, (Style.Bold, Foreground.Red)),
        (ERROR, Foreground.Red),
        (WARNING, Foreground.Yellow),
        (INFO, ()),
    )
    """The lowest level each style applies to, highest level first."""
    default_style: ClassVar[Code] = Style.Faint
    """The style for records below every level in `level_styles`."""

    @override
    def format(self, record: LogRecord) -> str:
        style = next((style for level, style in self.level_styles if record.levelno >= level), self.default_style)
        return ansi(super().format(record), style, enabled=supports_ansi(self.stream))


stream_handler = AnsiStreamHandler()
stream_handler.setFormatter(formatter)
stream_handler.setLevel(INFO)


class LazyFileHandler(FileHandler):
    """A FileHandler that creates its directory and file on the first write."""

    def __init__(self, filename: str | Path) -> None:
        """Create the handler without touching the filesystem."""
        super().__init__(filename, delay=True)

    @override
    def _open(self) -> TextIOWrapper:
        Path(self.baseFilename).parent.mkdir(parents=True, exist_ok=True)
        return super()._open()


class PerNameFileHandler(Handler):
    """Write records of the given loggers to ``<directory>/<logger name>.log``, opened on first use."""

    def __init__(self, directory: str | Path, names: Container[str]) -> None:
        """Remember the directory and logger names without touching the filesystem."""
        super().__init__()
        self.directory = Path(directory)
        self.names = names
        self._children: dict[str, LazyFileHandler] = {}

    @override
    def emit(self, record: LogRecord) -> None:
        if record.name not in self.names:
            return
        child = self._children.get(record.name)
        if child is None:
            child = LazyFileHandler(self.directory / f"{record.name}.log")
            child.setFormatter(self.formatter)
            self._children[record.name] = child
        child.emit(record)

    @override
    def flush(self) -> None:
        for child in list(self._children.values()):
            child.flush()

    @override
    def close(self) -> None:
        for child in self._children.values():
            child.close()
        self._children.clear()
        super().close()
