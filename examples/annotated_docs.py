"""Describe a function in its annotations, and get the docstring from them.

``@document`` fills in ``__doc__`` for ``help()`` and pydoc. A Zensical build doesn't need the decorator.
Install ``herogold[docs]`` and load the extension in ``zensical.toml``, which reads the source instead::

    [project.plugins.mkdocstrings.handlers.python.options]
    docstring_style = "google"
    extensions = ["herogold.annotations.docs_extension"]
"""

from __future__ import annotations

import inspect
from typing import Annotated

from herogold.annotations import Raises, document


# No docstring, so every section comes from the annotations.
@document
def parse_port(
    text: Annotated[str, "Digits to read the port number from"],
) -> Annotated[
    int,
    "A port between 1 and 65535",
    Raises(ValueError, "If the text isn't a number, or is out of range"),
]:
    port = int(text)
    if not 0 < port <= 65535:  # noqa: PLR2004
        msg = f"port out of range: {port}"
        raise ValueError(msg)
    return port


# With a docstring, entries are added to the sections it already has.
@document
def connect(
    host: Annotated[str, "A name or an IP address"],
    port: int = 5432,
    timeout: Annotated[float, "Seconds to wait before giving up"] = 5.0,
) -> Annotated[str, "The address that was used", Raises(TimeoutError, "If the server doesn't answer in time")]:
    """Connect to a server.

    Args:
        port: Where the server listens.

    """
    return f"{host}:{port} (timeout {timeout}s)"


def main() -> None:
    for function in (parse_port, connect):
        # help(function) shows the same text.
        print(f"{function.__name__}{inspect.signature(function)}")
        print(inspect.getdoc(function), end="\n\n")


if __name__ == "__main__":
    main()
