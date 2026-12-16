from __future__ import annotations

import re

import pytest

from herogold.argparse import Actions, Argument, Namespace
from herogold.argparse.argument import ColorArgumentParser

_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def test_error_usage_matches_help_usage(capsys: pytest.CaptureFixture[str]) -> None:
    parser = _parser()
    help_usage = _plain(parser.format_help()).splitlines()[0]

    with pytest.raises(SystemExit):
        parser.parse_args([])
    error_usage = _plain(capsys.readouterr().err).splitlines()[0]

    assert error_usage == help_usage
    assert help_usage.startswith("usage: tool")
    assert "usage: usage:" not in help_usage


@pytest.mark.parametrize("color", [True, False])
def test_printed_output_is_styled_only_when_supported(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    color: bool,  # noqa: FBT001
) -> None:
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    if color:
        monkeypatch.setenv("FORCE_COLOR", "1")

    # Root namespaces share one module-level parser, so give this one its own.
    monkeypatch.setattr("herogold.argparse.argument.parser", ColorArgumentParser(prog="tool"))

    class Root(Namespace):
        """Root command."""

    for arguments in (["--help"], ["--help-full"], ["--unknown"]):
        with pytest.raises(SystemExit):
            Root._parser.parse_args(arguments)
        captured = capsys.readouterr()
        output = captured.out + captured.err
        assert "usage: " in _plain(output)
        assert ("\033[" in output) is color


def test_store_bool_rejects_non_bool_default_factory() -> None:
    """STORE_BOOL must reject factories that do not return a bool, or are not callable."""
    with pytest.raises(ValueError, match="default_factory"):
        Argument("flag", action=Actions.STORE_BOOL, default_factory=lambda: "x")
    with pytest.raises(ValueError, match="default_factory"):
        Argument("flag", action=Actions.STORE_BOOL, default_factory="x")  # type: ignore[arg-type]
    Argument("flag", action=Actions.STORE_BOOL, default_factory=lambda: True)


def test_explicit_type_wins_over_subscripted_type() -> None:
    """An explicit type_ takes precedence over the type stored via Argument[T]."""

    def parse_hex(s: str) -> int:
        return int(s, 16)

    assert Argument[int]("n", type_=parse_hex, default=0).type is parse_hex
    assert Argument("n", type_=parse_hex, default=0).type is parse_hex
    assert Argument[int]("n", default=0).type is int


def _plain(text: str) -> str:
    return _ANSI.sub("", text)


def _parser() -> ColorArgumentParser:
    parser = ColorArgumentParser(prog="tool")
    parser.add_argument("paths", nargs="+")
    parser.add_argument("--check", action="store_true")
    return parser
