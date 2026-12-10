"""Advanced filtering: a hand-built schema over plain dicts, a custom type, a computed attribute.

It also combines a query result with other predicates, and writes a second compiler
that explains a query as text. Run with `uv run python -m examples.filtering_advanced`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from functools import total_ordering
from operator import itemgetter
from typing import TYPE_CHECKING, TypedDict

from herogold.filtering import Attribute, Engine, Schema
from herogold.filtering.engine import Compiler
from herogold.logic.predicate import predicate

if TYPE_CHECKING:
    from herogold.filtering.core import Condition


@total_ordering  # one ordering method is enough: the others are filled in
@dataclass(frozen=True)
class Version:
    """A version such as 1.10.2, compared number by number."""

    parts: tuple[int, ...]

    @classmethod
    def parse(cls, raw: str) -> Version:
        return cls(tuple(int(part) for part in raw.split(".")))

    def __lt__(self, other: Version) -> bool:
        return self.parts < other.parts


class Product(TypedDict):
    sku: str
    name: str
    price: float
    added: date
    version: Version


PRODUCTS: list[Product] = [
    {"sku": "A1", "name": "Standing desk", "price": 420.0, "added": date(2024, 1, 5), "version": Version.parse("1.9")},
    {"sku": "B2", "name": "Desk lamp", "price": 35.5, "added": date(2024, 3, 9), "version": Version.parse("1.10")},
    {"sku": "C3", "name": "Monitor arm", "price": 89.0, "added": date(2024, 5, 20), "version": Version.parse("2.0.1")},
]
TODAY = date(2024, 6, 1)

# No model class is needed: each attribute says how to read its value.
schema = Schema(
    Product,
    [
        Attribute.build("sku", str, getter=itemgetter("sku")),
        Attribute.build("name", str, getter=itemgetter("name")),
        Attribute.build("price", float, getter=itemgetter("price"), doc="in euro"),
        Attribute.build("added", date, getter=itemgetter("added")),
        # A custom type: ordering comes from its dunder methods, parsing from parse=.
        Attribute.build("version", Version, getter=itemgetter("version"), parse=Version.parse),
    ],
    search=["name"],
)


@schema.attribute("age", int, doc="days since it was added")  # a computed attribute
def _age(product: Product) -> int:
    return (TODAY - product["added"]).days


engine = Engine(schema)


@predicate()
def in_stock(product: Product) -> bool:
    return product["sku"] != "B2"


class ExplainCompiler(Compiler[Product, str]):
    """A second compiler: turn a query into a sentence. Database adapters follow the same shape."""

    def condition(self, c: Condition) -> str:
        return f"{c.attribute.name} {c.op.symbol} {c.value}"

    def search(self, word: str) -> str:
        return f"text contains {word!r}"

    def not_(self, inner: str) -> str:
        return f"not ({inner})"

    def and_(self, parts: list[str]) -> str:
        return "(" + " and ".join(parts) + ")" if parts else "everything"

    def or_(self, parts: list[str]) -> str:
        return "(" + " or ".join(parts) + ")" if parts else "nothing"


def cheap_and_in_stock(product: Product) -> bool:
    """Combine a query with a hand-written predicate: `matches` returns a `Predicate`."""
    return (engine.matches(product, "price:<100") & in_stock(product))()


def main() -> None:
    print(schema.describe(), end="\n\n")

    for query in [
        "version:>=1.10",  # compares as numbers, so 1.10 is above 1.9
        "age:<100 price:<100",
        "desk -price:>100",
    ]:
        print(f"{query:<24} {[p['sku'] for p in engine.apply(PRODUCTS, query)]}")

    print("\ncheap and in stock:", [p["sku"] for p in PRODUCTS if cheap_and_in_stock(p)])

    explain = ExplainCompiler(schema)
    print("\n" + explain.compile(engine.parse("desk (price:<100 OR version:>=2) -added:>2024-04-01")))


if __name__ == "__main__":
    main()
