# /// script
# requires-python = ">=3.12"
# dependencies = ["herogold", "multimethod"]
#
# [tool.uv.sources]
# herogold = { path = "..", editable = true }
# ///
"""Time herogold.dispatch against functools.singledispatch and multimethod.multidispatch.

Run with `uv run examples/dispatch_benchmark.py`. It prints the Markdown table that is in
src/herogold/dispatch/README.md. Times are nanoseconds, and each one is the best of several rounds.
"""

from __future__ import annotations

import gc
import sys
from functools import partial, singledispatch
from time import perf_counter_ns
from types import GenericAlias
from typing import TYPE_CHECKING, Any

from multimethod import multidispatch  # ty: ignore

from herogold.dispatch import fast_multidispatch, fast_singledispatch

if TYPE_CHECKING:
    from collections.abc import Callable

type Dispatcher = Callable[..., Any]
type Make = Callable[..., Dispatcher]
type Scenario = tuple[str, int, Callable[[Make], Any], Callable[[Any], object], int]
"""A label, the runs per round, the untimed setup, the timed work, and the calls that the work makes."""

ROUNDS = 12


def noop(*_: object) -> None:
    """Do nothing, so that only dispatch is measured."""


def classes(count: int) -> list[type]:
    return [type(f"T{i}", (), {}) for i in range(count)]


def build(rules: list[tuple[Any, ...]], make: Make) -> Dispatcher:
    fun: Any = make(noop)
    for rule in rules:
        fun.register(*rule)(noop)
    return fun


def hot(label: str, rules: list[tuple[Any, ...]], *args: object) -> Scenario:
    """Repeat one call."""

    def work(fun: Dispatcher) -> None:
        for _ in range(5000):
            fun(*args)

    return label, 2, partial(build, rules), work, 5000


def create(label: str, rules: list[tuple[Any, ...]]) -> Scenario:
    """Create a dispatcher and register its rules."""
    return label, 60, lambda make: make, partial(build, rules), 1


def first(label: str, rules: list[tuple[Any, ...]], *args: object) -> Scenario:
    """Make the first call with these classes."""
    return label, 60, partial(build, rules), lambda fun: fun(*args), 1


def cycle(label: str, rules: list[tuple[Any, ...]], calls: list[tuple[Any, ...]]) -> Scenario:
    """Make every call in turn, after two untimed laps that fill the cache."""

    def lap(fun: Dispatcher) -> None:
        for args in calls:
            fun(*args)

    def warm(make: Make) -> Dispatcher:
        fun = build(rules, make)
        lap(fun)
        lap(fun)
        return fun

    return label, 1, warm, lap, len(calls)


def measure(scenario: Scenario, pair: tuple[Any, Any]) -> list[float]:
    _, runs, setup, work, calls = scenario
    found = [float("inf"), float("inf")]
    for _ in range(ROUNDS):
        # Both run in every round, so that a slow moment on the machine hits them alike.
        for index, make in enumerate(pair):
            for _ in range(runs):
                state = setup(make)
                start = perf_counter_ns()
                work(state)
                found[index] = min(found[index], (perf_counter_ns() - start) / calls)
    return found


def table(names: tuple[str, str], pair: tuple[Any, Any], scenarios: list[Scenario]) -> None:
    print(f"\n| | `{names[0]}` | `{names[1]}` | Speedup |\n|---|---:|---:|---:|")
    for scenario in scenarios:
        reference, fast = measure(scenario, pair)
        print(f"| {scenario[0]} | {reference:,.0f} | {fast:,.0f} | {reference / fast:.1f}x |", flush=True)


def main() -> None:
    gc.disable()
    print(f"Python {sys.version.split()[0]}, times in nanoseconds")
    some, many = classes(50), [cls() for cls in classes(8192)]
    value, sub = some[-1](), type("Sub", (some[-1],), {})()
    singles, pairs = [(cls,) for cls in some[:5]], [(cls, cls) for cls in some]
    table(
        ("functools.singledispatch", "fast_singledispatch"),
        (singledispatch, fast_singledispatch),
        [
            hot("Repeated call", singles, some[0]()),
            create("Create and register 5 classes", singles),
            first("First call with a class", singles, some[0]()),
            cycle("1,000 argument classes in turn", singles, [(item,) for item in many[:1000]]),
            cycle("8,192 argument classes in turn", singles, [(item,) for item in many]),
        ],
    )
    table(
        ("multimethod.multidispatch", "fast_multidispatch"),
        (multidispatch, fast_multidispatch),
        [
            hot("Repeated call, 1 argument", [(int,)], 1),
            hot("Repeated call, 2 arguments", [(int, int)], 1, 2),
            hot("Repeated call, 10 arguments", [(int,) * 10], *range(10)),
            hot("Repeated call, `list[int]` rule", [(list[int], int)], [1], 1),
            hot("Repeated call, 50 `list[...]` rules", [(GenericAlias(list, cls), int) for cls in some], [value], 1),
            create("Create and register 5 rules", pairs[:5]),
            first("First call with subclasses, 50 rules", pairs, sub, sub),
            first("First call, `list[int]` rule", [(list[int], int)], [1], 1),
            cycle("1,000 class pairs in turn", pairs[:10], [(item, item) for item in many[:1000]]),
            cycle("8,192 class pairs in turn", pairs[:10], [(item, item) for item in many]),
        ],
    )


if __name__ == "__main__":
    main()
