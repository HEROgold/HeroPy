from __future__ import annotations

import io
import logging

import pytest

from herogold.log import AnsiStreamHandler, setup, teardown


@pytest.fixture(autouse=True)
def _force_color(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("FORCE_COLOR", "1")
    yield
    teardown()


@pytest.mark.parametrize(
    ("level", "expected"),
    [
        (logging.DEBUG, "\033[2mhello\033[0m"),
        (logging.INFO, "hello"),
        (logging.WARNING, "\033[33mhello\033[0m"),
        (logging.ERROR, "\033[31mhello\033[0m"),
        (logging.ERROR + 5, "\033[31mhello\033[0m"),
        (logging.CRITICAL, "\033[1;31mhello\033[0m"),
    ],
)
def test_handler_styles_by_level(level: int, expected: str) -> None:
    assert AnsiStreamHandler(io.StringIO()).format(_record(level)) == expected


def test_handler_is_plain_without_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FORCE_COLOR")
    assert AnsiStreamHandler(io.StringIO()).format(_record(logging.ERROR)) == "hello"


def test_setup_colors_the_stream_and_not_the_files(tmp_path, capsys: pytest.CaptureFixture[str]) -> None:
    setup(tmp_path)
    logging.getLogger("herogold.testcolor").error("boom")

    assert capsys.readouterr().err.startswith("\033[31m")
    text = (tmp_path / "_global.log").read_text()
    assert "boom" in text
    assert "\033" not in text


def _record(level: int) -> logging.LogRecord:
    return logging.LogRecord("name", level, __file__, 1, "hello", None, None)
