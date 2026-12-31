"""The documentation a function carries in its annotations."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class Raises:
    """Marker in a return annotation for an exception the function raises.

    Attributes:
        exception_type: The exception class.
        description: When the function raises it.

    """

    exception_type: type[BaseException]
    description: str


@dataclass(slots=True)
class Metadata:
    """What one function's annotations document.

    Attributes:
        params: Description by parameter name.
        returns: Description of the return value, empty when there is none.
        raises: Exception name and description pairs, in annotation order.

    """

    params: dict[str, str] = field(default_factory=dict)
    returns: str = ""
    raises: list[tuple[str, str]] = field(default_factory=list)

    def __bool__(self) -> bool:
        """Whether there is anything to document."""
        return bool(self.params or self.returns or self.raises)
