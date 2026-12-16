from __future__ import annotations

import io
import sys

import pytest

from herogold.ansi import (
    Background,
    Code,
    ControlCode,
    Foreground,
    Layer,
    Style,
    TrueColor,
    ansi,
    strip_ansi,
    supports_ansi,
)
from herogold.colors import Regular

ERROR = (Style.Bold, Foreground.Red)


class FakeTerminal(io.StringIO):
    """Claims to be a terminal, but has no file descriptor."""

    def isatty(self) -> bool:
        return True


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("NO_COLOR", "FORCE_COLOR", "TERM"):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize(
    ("codes", "start"),
    [
        ((Foreground.Red,), "\033[31m"),
        ((Style.Bold, Foreground.Red, Background.BrightWhite), "\033[1;31;107m"),
        ((ERROR,), "\033[1;31m"),
        (((ERROR, Style.Underline),), "\033[1;31;4m"),
        ((iter(ERROR),), "\033[1;31m"),
        ((TrueColor(0xFF8800),), "\033[38;2;255;136;0m"),
        ((TrueColor(0x000001, Layer.Background),), "\033[48;2;0;0;1m"),
    ],
)
def test_ansi_wraps_text_in_one_sequence(codes: tuple[Code, ...], start: str) -> None:
    styled = ansi("hello", *codes, enabled=True)
    assert styled == f"{start}hello\033[0m"
    assert strip_ansi(styled) == "hello"


@pytest.mark.parametrize("codes", [(), ((),)])
def test_ansi_without_codes_returns_text_unchanged(codes: tuple[Code, ...]) -> None:
    assert ansi("hello", *codes, enabled=True) == "hello"


def test_nested_ansi_restores_outer_style() -> None:
    inner = ansi("b", Style.Bold, enabled=True)
    assert ansi(f"a {inner} c", Foreground.Red, enabled=True) == "\033[31ma \033[1mb\033[0m\033[31m c\033[0m"


@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize("code", [ControlCode.Bell, 31, "31", Regular.Red])
def test_ansi_rejects_values_that_are_not_codes(code: object, enabled: bool) -> None:  # noqa: FBT001
    with pytest.raises(TypeError, match="not an ANSI code"):
        ansi("hello", code, enabled=enabled)


@pytest.mark.parametrize("value", [-1, 0x1000000])
def test_true_color_out_of_range(value: int) -> None:
    with pytest.raises(OverflowError):
        ansi("hello", TrueColor(value))


def test_ansi_follows_stdout_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdout", io.StringIO())
    assert ansi("hello", ERROR) == "hello"
    monkeypatch.setenv("FORCE_COLOR", "1")
    assert ansi("hello", ERROR) == "\033[1;31mhello\033[0m"


@pytest.mark.parametrize(
    ("environment", "expected"),
    [
        ({}, False),
        ({"FORCE_COLOR": "1"}, True),
        ({"FORCE_COLOR": ""}, False),
        ({"NO_COLOR": "1", "FORCE_COLOR": "1"}, False),
    ],
)
def test_supports_ansi_environment(
    monkeypatch: pytest.MonkeyPatch,
    environment: dict[str, str],
    expected: bool,  # noqa: FBT001
) -> None:
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    assert supports_ansi(io.StringIO()) is expected


def test_supports_ansi_without_stdout(monkeypatch: pytest.MonkeyPatch) -> None:
    """sys.stdout is None under pythonw."""
    monkeypatch.setattr(sys, "stdout", None)
    assert supports_ansi() is False


def test_supports_ansi_on_a_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("herogold.ansi._enable_windows_sequences", lambda _fileno: True)
    assert supports_ansi(FakeTerminal()) is True
    monkeypatch.setenv("TERM", "dumb")
    assert supports_ansi(FakeTerminal()) is False


@pytest.mark.skipif(sys.platform != "win32", reason="only the Windows console has to turn sequences on")
def test_windows_terminal_without_a_file_is_unsupported() -> None:
    assert supports_ansi(FakeTerminal()) is False
