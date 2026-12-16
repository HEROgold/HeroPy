"""Compare the dispatchers with a reference on random classes, rules and calls."""

from __future__ import annotations

import random
from abc import ABC
from functools import singledispatch
from typing import Any

import pytest

from herogold.dispatch import fast_multidispatch, fast_singledispatch


def random_classes(rng: random.Random) -> list[type]:
    """Create a hierarchy with ABCs and multiple inheritance."""
    found: list[type] = [type("A0", (ABC,), {}), type("A1", (ABC,), {}), type("C0", (), {})]
    while len(found) < 10:
        bases = tuple(rng.sample(found, rng.choice([0, 1, 1, 2])))
        try:
            found.append(type(f"C{len(found)}", bases, {}))
        except TypeError:  # No consistent method resolution order.
            continue
    return found


def outcome(fun: Any, *args: object) -> object:
    """Call and return the result, or the kind of error."""
    try:
        return fun(*args)
    except (TypeError, RuntimeError) as error:
        return type(error), str(error).split("(")[0] if isinstance(error, TypeError) else None


@pytest.mark.parametrize("seed", range(150))
def test_single_matches_functools(seed: int) -> None:
    rng = random.Random(seed)  # noqa: S311
    classes = random_classes(rng)
    pair = [make(lambda _: "default") for make in (singledispatch, fast_singledispatch)]
    for step in range(60):
        action = rng.random()
        if action < 0.15:
            hint = rng.choice(classes) if rng.random() < 0.7 else rng.choice(classes) | rng.choice(classes)
            for fun in pair:
                fun.register(hint)(lambda _, step=step: step)
        elif action < 0.2:
            abstract, cls = rng.choice(classes[:2]), rng.choice(classes[2:])
            if not issubclass(abstract, cls):
                abstract.register(cls)  # ty: ignore
        else:
            cls = rng.choice(classes)
            value = cls()
            # functools misses a late `ABC.register` if the ABC was only registered in a union. A clean cache avoids that.
            pair[0]._clear_cache()
            assert outcome(pair[0], value) == outcome(pair[1], value)
            assert outcome(lambda cls=cls: pair[0].dispatch(cls)(None)) == outcome(lambda cls=cls: pair[1].dispatch(cls)(None))


def search(rules: dict[tuple[type, ...], int], args: list[object]) -> object:
    """Find the most specific matching rule by comparing every rule with every other one."""

    def covers(wide: tuple[type, ...], narrow: tuple[type, ...]) -> bool:
        return len(wide) <= len(narrow) and all(map(issubclass, narrow, wide))

    matches = [rule for rule in rules if covers(rule, tuple(type(arg) for arg in args))]
    if not matches:
        return "default"
    best = [rule for rule in matches if all(covers(other, rule) for other in matches)]
    return rules[best[0]] if best else (TypeError, "Ambiguous dispatch for ")


@pytest.mark.parametrize("seed", range(150))
def test_multi_matches_a_brute_force_search(seed: int) -> None:
    rng = random.Random(seed)  # noqa: S311
    classes = random_classes(rng)
    # Without ABCs, rules are found through an index by first class, so test both.
    usable = classes if seed % 2 == 0 else [cls for cls in classes if type(cls) is type]
    fun = fast_multidispatch(lambda *_: "default")
    rules: dict[tuple[type, ...], int] = {}
    for step in range(80):
        if rng.random() < 0.2:
            rule = tuple(rng.choice(usable) for _ in range(rng.choice([1, 2, 2, 3])))
            rules[rule] = step
            fun.register(*rule)(lambda *_, step=step: step)
        else:
            args = [rng.choice(usable)() for _ in range(rng.choice([0, 1, 2, 2, 3, 4]))]
            assert outcome(fun, *args) == search(rules, args)
