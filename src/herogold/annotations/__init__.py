"""Documentation from ``Annotated`` metadata.

Describe parameters and return values with strings in ``Annotated``, and exceptions with :class:`Raises`::

    @document
    def parse(text: Annotated[str, "The text to parse"]) -> Annotated[
        int,
        "The parsed number",
        Raises(ValueError, "If the text isn't a number"),
    ]: ...

``@document`` writes the ``Args:``, ``Returns:`` and ``Raises:`` sections into ``__doc__`` for ``help()``
and pydoc. Documentation builds that use Griffe, such as mkdocstrings in Zensical, read the source instead.
Install ``herogold[docs]`` and add ``herogold.annotations.docs_extension`` to the handler's ``extensions``.
"""

from __future__ import annotations

from herogold.annotations._metadata import Raises
from herogold.annotations._runtime import document

__all__ = ["Raises", "document"]
