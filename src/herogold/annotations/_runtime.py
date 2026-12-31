"""Documentation of live functions, for ``help()`` and pydoc."""

from __future__ import annotations

import inspect
from typing import TYPE_CHECKING, Annotated, get_args, get_origin, get_type_hints

from herogold.annotations._docstring import GoogleDocstring
from herogold.annotations._metadata import Raises
from herogold.annotations._reader import AnnotationReader

if TYPE_CHECKING:
    from collections.abc import Callable


class RuntimeReader(AnnotationReader[object, object]):
    """Read evaluated annotations."""

    def split(self, annotation: object) -> tuple[object, list[object]]:
        """Return the inner type and metadata of an ``Annotated``."""
        if get_origin(annotation) is not Annotated:
            return annotation, []
        inner, *items = get_args(annotation)
        return inner, items

    def text(self, item: object) -> str | None:
        """Return a string item."""
        return item if isinstance(item, str) else None

    def raised(self, item: object) -> tuple[str, str] | None:
        """Return the name and description of a ``Raises`` item."""
        if not isinstance(item, Raises):
            return None
        return item.exception_type.__name__, item.description


def document[F: Callable[..., object]](fn: F) -> F:
    """Write a function's ``Annotated`` metadata into its docstring.

    Use it when something reads ``__doc__`` while the program runs, such as ``help()``, pydoc or a tool
    that builds help text from docstrings.

    Don't use it on functions that a framework configures through ``Annotated``, such as FastAPI routes
    or Typer commands, because it removes that metadata from the signature. A documentation site doesn't
    need it either: load ``herogold.annotations.docs_extension`` instead.

    ``__signature__`` is set to show the plain types. A function without descriptions or ``Raises``
    stays as it was. Under ``@classmethod`` or ``@staticmethod``, put ``@document`` closest to ``def``.

    Args:
        fn: The function to document.

    Returns:
        The same function.

    Raises:
        NameError: If an annotation names something that doesn't exist yet.

    """
    hints = get_type_hints(fn, include_extras=True)
    signature = inspect.signature(fn)
    metadata, types, return_type = RuntimeReader().read(
        ((name, hints.get(name, parameter.annotation)) for name, parameter in signature.parameters.items()),
        hints.get("return", signature.return_annotation),
    )
    if not metadata:
        return fn
    # Not inspect.getdoc, which would copy a parent method's docstring.
    fn.__doc__ = GoogleDocstring(inspect.cleandoc(fn.__doc__ or "")).merge(metadata)
    fn.__signature__ = signature.replace(  # ty: ignore[missing-attribute]
        parameters=[parameter.replace(annotation=types[name]) for name, parameter in signature.parameters.items()],
        return_annotation=return_type,
    )
    return fn
