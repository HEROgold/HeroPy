"""Functions that pick their implementation from the classes of their arguments."""

from __future__ import annotations

from .multi import MultiDispatcher, multidispatch
from .single import SingleDispatcher, singledispatch

__all__ = ["MultiDispatcher", "SingleDispatcher", "multidispatch", "singledispatch"]
