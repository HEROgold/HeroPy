"""Build styles with herogold.ansi: single codes, reusable styles, nesting and 24-bit colors."""

from __future__ import annotations

from herogold.ansi import Background, Foreground, Layer, Style, TrueColor, ansi
from herogold.rainbow import RAINBOW

# A style is a plain tuple of codes, and styles can contain other styles.
ERROR = (Style.Bold, Foreground.Red)
ALERT = (ERROR, Style.Underline)
BADGE = (Style.Bold, Foreground.Black, Background.BrightYellow)


def rainbow(text: str) -> str:
    """Give each character its own color, spread over the whole palette."""
    step = len(RAINBOW) // max(len(text), 1)
    return "".join(ansi(char, TrueColor(RAINBOW[index * step])) for index, char in enumerate(text))


def main() -> None:
    print(ansi("one code", Foreground.Green))
    print(ansi("several codes", Style.Italic, Foreground.Cyan))
    print(ansi("a reusable style", ERROR))
    print(ansi("a style built from another style", ALERT))
    print(ansi(" BADGE ", BADGE), "next to plain text")

    # The outer color comes back after the inner style ends.
    name = ansi("config.toml", Style.Bold)
    print(ansi(f"could not read {name}, using defaults", Foreground.Yellow))

    print(ansi("24-bit text", TrueColor(0xFF8800)), ansi("24-bit background", TrueColor(0x224488, Layer.Background)))
    print(rainbow("every color of the rainbow"))


if __name__ == "__main__":
    main()
