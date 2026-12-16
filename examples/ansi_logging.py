"""Log to a colored terminal and a plain log file at the same time."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from typing import ClassVar

from herogold.ansi import Background, Code, Foreground, Style
from herogold.log import CRITICAL, WARNING, AnsiStreamHandler, LoggerMixin, getLogger, setup, teardown


class Worker(LoggerMixin):
    """Logs one record at each level that the terminal shows."""

    def run(self) -> None:
        self.logger.info("started")
        self.logger.warning("queue is almost full")
        self.logger.error("job %d failed", 7)
        self.logger.critical("out of memory")


class LoudHandler(AnsiStreamHandler):
    """Override the styles in a subclass to change the colors."""

    level_styles: ClassVar[tuple[tuple[int, Code], ...]] = (
        (CRITICAL, (Style.Bold, Foreground.White, Background.Red)),
        (WARNING, (Style.Bold, Foreground.Yellow)),
    )


def main() -> None:
    with TemporaryDirectory() as directory:
        # The terminal handler that setup() installs adds the colors. The log files never get them.
        setup(directory)
        Worker().run()
        teardown()
        print("\n_global.log:")
        print((Path(directory) / "_global.log").read_text())

    # The handler also works without setup().
    logger = getLogger("loud")
    logger.addHandler(LoudHandler())
    logger.warning("custom warning style")
    logger.critical("custom critical style")


if __name__ == "__main__":
    main()
