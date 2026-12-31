"""What the runtime and source readers of annotations share."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

from herogold.annotations._metadata import Metadata

if TYPE_CHECKING:
    from collections.abc import Iterable


class AnnotationReader[Annotation, Item](ABC):
    """Collect :class:`Metadata` from annotations, however they are represented."""

    @abstractmethod
    def split(self, annotation: Annotation) -> tuple[Annotation, list[Item]]:
        """Return the inner type and metadata of an ``Annotated``, else the annotation and nothing."""

    @abstractmethod
    def text(self, item: Item) -> str | None:
        """Return the item's description, if it is one."""

    @abstractmethod
    def raised(self, item: Item) -> tuple[str, str] | None:
        """Return the exception name and description, if the item is a ``Raises``."""

    def read(
        self,
        parameters: Iterable[tuple[str, Annotation]],
        returns: Annotation,
    ) -> tuple[Metadata, dict[str, Annotation], Annotation]:
        """Read a signature.

        Returns:
            The metadata, the inner type of each parameter and the inner return type.

        """
        metadata = Metadata()
        types: dict[str, Annotation] = {}
        for name, annotation in parameters:
            types[name], items = self.split(annotation)
            if description := self._describe(items):
                metadata.params[name] = description
        return_type, items = self.split(returns)
        metadata.returns = self._describe(items)
        metadata.raises = [raised for item in items if (raised := self.raised(item))]
        return metadata, types, return_type

    def _describe(self, items: list[Item]) -> str:
        return " ".join(text for item in items if (text := self.text(item)))
