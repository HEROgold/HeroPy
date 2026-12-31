"""Griffe extension that documents functions from their ``Annotated`` metadata.

It reads source only and never imports the documented code, so descriptions must be string literals.
Needs ``herogold[docs]``. In ``zensical.toml``::

    [project.plugins.mkdocstrings.handlers.python.options]
    extensions = ["herogold.annotations.docs_extension"]
"""

from __future__ import annotations

import ast

import griffe

from herogold.annotations._docstring import GoogleDocstring
from herogold.annotations._reader import AnnotationReader

__all__ = ["AnnotatedDocs"]

_ANNOTATED = {"typing.Annotated", "typing_extensions.Annotated"}
_RAISES = {"herogold.annotations.Raises", "herogold.annotations._metadata.Raises"}

logger = griffe.get_logger("herogold.annotations")

type _Item = str | griffe.Expr


def _literal(item: _Item | None) -> str | None:
    """Return the value of a string literal, which Griffe keeps as quoted source."""
    if not isinstance(item, str):
        return None
    value = ast.literal_eval(item)
    return value if isinstance(value, str) else None


class SourceReader(AnnotationReader["str | griffe.Expr | None", _Item]):
    """Read annotations as Griffe expressions."""

    def split(self, annotation: str | griffe.Expr | None) -> tuple[str | griffe.Expr | None, list[_Item]]:
        """Return the inner type and metadata of an ``Annotated``."""
        if not (
            isinstance(annotation, griffe.ExprSubscript)
            and isinstance(annotation.left, griffe.Expr)
            and annotation.left.canonical_path in _ANNOTATED
            and isinstance(annotation.slice, griffe.ExprTuple)
        ):
            return annotation, []
        inner, *items = annotation.slice.elements
        return inner, items

    def text(self, item: _Item) -> str | None:
        """Return a string literal item."""
        return _literal(item)

    def raised(self, item: _Item) -> tuple[str, str] | None:
        """Return the name and description of a ``Raises(...)`` call, warning when it can't be read."""
        if not (isinstance(item, griffe.ExprCall) and item.function.canonical_path in _RAISES):
            return None
        arguments = dict(zip(("exception_type", "description"), item.arguments, strict=False))
        arguments |= {a.name: a.value for a in item.arguments if isinstance(a, griffe.ExprKeyword)}
        exception = arguments.get("exception_type")
        description = _literal(arguments.get("description"))
        if exception is None or description is None:
            logger.warning("Skipped %s: the description must be a string literal", item)
            return None
        return str(exception).rsplit(".", 1)[-1], description


class _GriffeDocstring(GoogleDocstring):
    def return_entry(self, description: str) -> str:
        """Keep Griffe from reading the text before a colon as the return value's name."""
        return f": {description}" if ":" in description else description


class AnnotatedDocs(griffe.Extension):
    """Add ``Args:``, ``Returns:`` and ``Raises:`` entries and show plain types."""

    def on_function(self, *, func: griffe.Function, **kwargs: object) -> None:  # noqa: ARG002
        """Document one function from its annotations."""
        metadata, types, return_type = SourceReader().read(
            ((parameter.name, parameter.annotation) for parameter in func.parameters),
            func.returns,
        )
        if not metadata:
            return
        for parameter in func.parameters:
            parameter.annotation = types[parameter.name]
        func.returns = return_type
        if func.docstring is None:
            func.docstring = griffe.Docstring("", parent=func, parser="google")
        func.docstring.value = _GriffeDocstring(func.docstring.value).merge(metadata)
