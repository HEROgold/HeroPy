"""Check that every table Class is present.

The script checks that every SQLModel table class defined in
the `__all__` list of `tables/__init__.py`.

Prints green for found, yellow for extra's, red for missing. Exits with code 1 if any are missing.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path
from types import EllipsisType, NoneType

from .config import DbConfig

GREEN = "\x1b[32m"
YELLOW = "\x1b[33m"
RED = "\x1b[31m"
RESET = "\x1b[0m"


class TableCheck:
    """Namespace for table check functions."""

    models_dir = DbConfig("models")
    """Directory where the table classes are defined."""


def _is_table_keyword(kw: ast.keyword) -> bool:
    """Return whether `kw` is the `table=True` class keyword."""
    match kw:
        case ast.keyword(arg="table", value=ast.Constant(value=True)):
            return True
        case _:
            return False


def find_table_classes(py_path: Path) -> list[str]:
    """Find all class names in the given Python file that define SQLModel tables."""
    src = py_path.read_text(encoding="utf8")
    tree = ast.parse(src)
    names: list[str] = []

    for node in ast.walk(tree):
        match node:
            # Check for keyword table=True in class definition (e.g. class X(SQLModel, table=True))
            case ast.ClassDef(keywords=keywords) if any(_is_table_keyword(kw) for kw in keywords):
                names.append(node.name)
            case _:
                pass

    return names


def load_all_list(init_path: Path) -> list[str]:
    """Load the __all__ list from the given __init__.py file."""
    src = init_path.read_text(encoding="utf8")
    tree = ast.parse(src)

    for node in tree.body:
        # Look for assignment to __all__
        match node:
            case ast.Assign(targets=targets, value=ast.List(elts=elts) | ast.Tuple(elts=elts)) if any(
                isinstance(target, ast.Name) and target.id == "__all__" for target in targets
            ):
                items: list[str] = []
                for elt in elts:
                    match elt:
                        case ast.Constant(value=str() as text):
                            items.append(text)
                        case ast.Constant():
                            add_decoded_item(items, elt)
                        case _:
                            pass
                return items
            case _:
                pass
    return []


def add_decoded_item(items: list[str], elt: ast.Constant) -> None:
    """Add a decoded item to the list based on the type of the constant."""
    match elt.value:
        case str():
            items.append(elt.value)
        case bytes():
            items.append(elt.value.decode("utf8"))
        # pyrefly: ignore [unreachable-match-case]
        case bytearray():
            items.append(elt.value.decode("utf8"))
        # pyrefly: ignore [unreachable-match-case]
        case memoryview():
            items.append(elt.value.tobytes().decode("utf8"))
        case int() | float() | complex() | EllipsisType() | NoneType():
            items.append(str(elt.value))


def main() -> int:
    """Entry point."""
    root = Path(__file__).parent
    tables_dir = root / TableCheck.models_dir
    init_file = root / "__init__.py"

    if not tables_dir.exists():
        return 2

    py_files = list(tables_dir.rglob("*.py"))

    table_classes: list[str] = []
    for p in py_files:
        table_classes.extend(find_table_classes(p))

    table_classes = sorted(set(table_classes))

    all_list = load_all_list(init_file)
    all_set = set(all_list)

    any_missing = False
    for name in table_classes:
        if name in all_set:
            print(f"{GREEN}FOUND: {name}{RESET}")  # noqa: T201
        else:
            any_missing = True
            print(f"{RED}MISSING: {name}{RESET}")  # noqa: T201

    # Also show classes that are in __all__ but not discovered (optional)
    extras = sorted([x for x in all_list if x not in table_classes])
    if extras:
        for _x in extras:
            print(f"{YELLOW}EXTRA: {_x}{RESET}")  # noqa: T201

    return 1 if any_missing else 0


if __name__ == "__main__":
    sys.exit(main())
