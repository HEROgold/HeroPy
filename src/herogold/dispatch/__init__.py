"""Functions that pick their implementation from the classes of their arguments."""

from __future__ import annotations

from .multi import MultiDispatcher, fast_multidispatch
from .single import SingleDispatcher, fast_singledispatch

__all__ = ["MultiDispatcher", "SingleDispatcher", "fast_multidispatch", "fast_singledispatch"]
