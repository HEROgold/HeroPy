"""What herogold.ansi does when the output can't show styles.

Run this in a few ways to compare the output:

    uv run examples/ansi_fallback.py
    uv run examples/ansi_fallback.py > out.txt

Setting NO_COLOR=1 turns styles off in a terminal, and FORCE_COLOR=1 keeps them in a file or a CI log.
"""

from __future__ import annotations

import sys

from herogold.ansi import Foreground, Style, ansi, strip_ansi, supports_ansi


def warn(message: str) -> None:
    """Print to stderr, which can be a terminal while stdout is a file, or the other way around."""
    print(ansi(message, Foreground.Yellow, enabled=supports_ansi(sys.stderr)), file=sys.stderr)


def discord_code_block(text: str) -> str:
    """Discord shows styles in `ansi` code blocks, so this always needs them, also when the bot has no terminal."""
    return f"```ansi\n{ansi(text, Style.Bold, Foreground.Green, enabled=True)}\n```"


def main() -> None:
    print("stdout shows styles:", supports_ansi())
    print("stderr shows styles:", supports_ansi(sys.stderr))

    # No check needed: this is plain text when stdout can't show styles.
    print(ansi("done", Foreground.Green))
    warn("disk almost full")

    message = discord_code_block("online")
    print("for Discord:", repr(message))
    print("stripped:", repr(strip_ansi(message)))


if __name__ == "__main__":
    main()
