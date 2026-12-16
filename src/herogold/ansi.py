"""Helpers for printing colored text to the terminal using ANSI codes.

`ansi` returns the text unchanged when the output can't show styles, so callers never have to check.
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from enum import IntEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from _typeshed import SupportsWrite

PREFIX = "\033["
SUFFIX = "m"
_STYLE_SEQUENCE = re.compile(r"\x1b\[[0-9;:]*m")


class ControlCode(IntEnum):
    """Control characters. These are sent as-is and are not style codes."""

    Bell = 0x07
    Backspace = 0x08
    Tab = 0x09
    LineFeed = 0x0A
    FormFeed = 0x0C
    CarriageReturn = 0x0D
    Escape = 0x1B


class AnsiCode(IntEnum):
    """Base for codes that `ansi` accepts."""


class Style(AnsiCode):
    """Text attributes."""

    Reset = 0
    Bold = 1
    Faint = 2
    Italic = 3
    Underline = 4
    Blink = 5
    Reverse = 7
    Conceal = 8
    Strike = 9


class Foreground(AnsiCode):
    """Text colors."""

    Black = 30
    Red = 31
    Green = 32
    Yellow = 33
    Blue = 34
    Purple = 35
    Cyan = 36
    White = 37
    BrightBlack = 90
    BrightRed = 91
    BrightGreen = 92
    BrightYellow = 93
    BrightBlue = 94
    BrightPurple = 95
    BrightCyan = 96
    BrightWhite = 97


class Background(AnsiCode):
    """Background colors."""

    Black = 40
    Red = 41
    Green = 42
    Yellow = 43
    Blue = 44
    Purple = 45
    Cyan = 46
    White = 47
    BrightBlack = 100
    BrightRed = 101
    BrightGreen = 102
    BrightYellow = 103
    BrightBlue = 104
    BrightPurple = 105
    BrightCyan = 106
    BrightWhite = 107


class Layer(IntEnum):
    """What a `TrueColor` applies to."""

    Foreground = 38
    Background = 48


@dataclass(slots=True, frozen=True)
class TrueColor:
    """A 24-bit color such as `0xFF8800`."""

    value: int
    layer: Layer = Layer.Foreground


type Code = AnsiCode | TrueColor | Iterable[Code]


def _format(*parameters: int) -> str:
    """Return the ANSI escape sequence for the given parameters."""
    return f"{PREFIX}{';'.join(str(p) for p in parameters)}{SUFFIX}"


RESET = _format(Style.Reset)


def _parameters(code: Code) -> Iterator[int]:
    """Flatten a code, or any nesting of codes, into escape sequence parameters."""
    match code:
        case AnsiCode():
            yield code
        case TrueColor(value, layer):
            yield from (layer, 2, *value.to_bytes(3))
        case Iterable() if not isinstance(code, str):
            for inner in code:
                yield from _parameters(inner)
        case _:
            msg = f"not an ANSI code: {code!r}"
            raise TypeError(msg)


def supports_ansi(stream: SupportsWrite[str] | None = None) -> bool:
    """Return whether the stream, `sys.stdout` by default, shows ANSI styles.

    A non-empty `NO_COLOR` turns styles off and a non-empty `FORCE_COLOR` turns them on, in that order.
    Otherwise the stream has to be a terminal that understands escape sequences.
    """
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    if stream is None:
        stream = sys.stdout
    # sys.stdout is None under pythonw, and stand-ins for it don't always have these methods.
    isatty = getattr(stream, "isatty", None)
    fileno = getattr(stream, "fileno", None)
    if isatty is None or fileno is None or os.environ.get("TERM") == "dumb":
        return False
    return isatty() and _enable_windows_sequences(fileno)


def _enable_windows_sequences(fileno: Callable[[], int]) -> bool:
    """Turn on escape sequences in the Windows console, and return whether they work. Always True elsewhere."""
    if sys.platform != "win32":
        return True

    import ctypes  # noqa: PLC0415
    import msvcrt  # noqa: PLC0415
    from ctypes import wintypes  # noqa: PLC0415

    enable_virtual_terminal_processing = 0x0004
    try:
        handle = wintypes.HANDLE(msvcrt.get_osfhandle(fileno()))
    except OSError:  # The stream claims to be a terminal but has no file behind it, as in IDLE.
        return False
    kernel32 = ctypes.windll.kernel32
    mode = wintypes.DWORD()
    if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
        return False
    if mode.value & enable_virtual_terminal_processing:
        return True
    return bool(kernel32.SetConsoleMode(handle, mode.value | enable_virtual_terminal_processing))


def strip_ansi(text: str) -> str:
    """Return the text without its ANSI style sequences."""
    return _STYLE_SEQUENCE.sub("", text)


def ansi(text: str, *codes: Code, enabled: bool | None = None) -> str:
    """Return the text wrapped in one ANSI escape sequence for all given codes.

    By default this is a no-op unless `sys.stdout` shows styles. Pass `enabled=supports_ansi(stream)` for text
    that goes to another stream, or `enabled=True` for a target that isn't a terminal, such as a Discord message.
    """
    # Runs before the support check, so a wrong code fails everywhere and not only in a terminal.
    parameters = tuple(_parameters(codes))
    if enabled is None:
        enabled = supports_ansi()
    if not parameters or not enabled:
        return text
    start = _format(*parameters)
    # A nested ansi() ends with a reset, so turn this style back on after it.
    return f"{start}{text.replace(RESET, RESET + start)}{RESET}"
