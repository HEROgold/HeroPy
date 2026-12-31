"""Tests for documentation built from Annotated metadata."""

from __future__ import annotations

import inspect
from textwrap import dedent
from typing import TYPE_CHECKING, Annotated

import griffe
import pytest
from hypothesis import given
from hypothesis import strategies as st

from herogold.annotations import Raises, document
from herogold.annotations._docstring import GoogleDocstring
from herogold.annotations._metadata import Metadata

if TYPE_CHECKING:
    from pathlib import Path

METADATA = Metadata(params={"a": "From annotation"}, returns="The result", raises=[("ValueError", "Bad input")])


def test_merge_creates_every_section() -> None:
    assert GoogleDocstring("Summary.").merge(METADATA) == dedent("""\
        Summary.

        Args:
            a: From annotation

        Returns:
            The result

        Raises:
            ValueError: Bad input""")


def test_merge_appends_inside_existing_sections() -> None:
    text = dedent("""\
        Summary.

        Args:
            a (int): By hand.
            b: Other.

        Returns:
            Something.

        Raises:
            ValueError: By hand.

        Examples:
            >>> 1
        """)

    assert GoogleDocstring(text).merge(METADATA) == dedent("""\
        Summary.

        Args:
            a (int): By hand.
                From annotation
            b: Other.

        Returns:
            Something.
                The result

        Raises:
            ValueError: By hand.
            ValueError: Bad input

        Examples:
            >>> 1""")


@pytest.mark.parametrize("text", ["", "Summary.", "Args:\n    a: By hand.\n\nReturns:\n    Something."])
def test_merge_twice_changes_nothing(text: str) -> None:
    once = GoogleDocstring(text).merge(METADATA)

    assert GoogleDocstring(once).merge(METADATA) == once


def test_document_writes_docstring_and_plain_signature() -> None:
    @document
    def func(
        a: Annotated[str, "The first"],
        b: int = 1,
    ) -> Annotated[bool, "Status: done", Raises(ValueError, "Bad input"), Raises(TypeError, "Bad type")]:
        """Summary."""
        return True

    assert inspect.getdoc(func) == dedent("""\
        Summary.

        Args:
            a: The first

        Returns:
            Status: done

        Raises:
            ValueError: Bad input
            TypeError: Bad type""")
    assert str(inspect.signature(func)) == "(a: str, b: int = 1) -> bool"
    assert document(func).__doc__ == func.__doc__


def test_document_leaves_other_annotated_functions_alone() -> None:
    def func(a: Annotated[str, object()]) -> None:
        """Summary."""

    assert document(func) is func
    assert func.__doc__ == "Summary."
    assert not hasattr(func, "__signature__")


def test_document_raises_on_an_unresolvable_name() -> None:
    def func(a: Missing) -> None: ...  # noqa: F821  # ty: ignore[unresolved-reference]

    with pytest.raises(NameError):
        document(func)


SOURCE = '''\
from typing import Annotated

from herogold.annotations import Raises

MESSAGE = "not a literal"


def plain(
    a: Annotated[str, "The first"],
    *rest: Annotated[int, "The rest"],
) -> Annotated[bool, "Status: done", Raises(ValueError, "Bad input"), Raises(TypeError, description=MESSAGE)]:
    return True


def written(a: Annotated[str, "From annotation"]) -> None:
    """Summary.

    Args:
        a: By hand.
    """


def untouched(a: Annotated[str, object()]) -> None:
    """Summary."""


def undescribed() -> Annotated[None, Raises(ValueError), Raises(TypeError, "Bad type")]:
    """Summary."""


class Owner:
    def method(self, a: Annotated[str, "In a class"]) -> None:
        """Summary."""
'''


@pytest.fixture
def module(tmp_path: Path) -> griffe.Module:
    (tmp_path / "sample.py").write_text(SOURCE, encoding="utf-8")
    loaded = griffe.load(
        "sample",
        search_paths=[tmp_path],
        docstring_parser="google",
        extensions=griffe.load_extensions("herogold.annotations.docs_extension"),
        allow_inspection=False,
    )
    assert isinstance(loaded, griffe.Module)
    return loaded


def sections(function: griffe.Object) -> dict[str, list[tuple[str, str]]]:
    assert function.docstring
    return {
        section.kind.value: [(str(getattr(item, "name", "") or item.annotation), item.description) for item in section.value]
        for section in function.docstring.parsed
        if section.kind.value != "text"
    }


def test_extension_documents_a_function_without_docstring(module: griffe.Module) -> None:
    function = module["plain"]

    assert sections(function) == {
        "parameters": [("a", "The first"), ("rest", "The rest")],
        "returns": [("bool", "Status: done")],
        "raises": [("ValueError", "Bad input")],
    }
    assert [str(parameter.annotation) for parameter in function.parameters] == ["str", "int"]
    assert str(function.returns) == "bool"


def test_extension_appends_to_a_hand_written_entry(module: griffe.Module) -> None:
    assert sections(module["written"]) == {"parameters": [("a", "By hand.\nFrom annotation")]}


def test_extension_skips_a_raises_without_description(module: griffe.Module) -> None:
    assert sections(module["undescribed"]) == {"raises": [("TypeError", "Bad type")]}


def test_extension_documents_methods(module: griffe.Module) -> None:
    assert sections(module["Owner.method"]) == {"parameters": [("a", "In a class")]}


def test_extension_leaves_other_annotated_functions_alone(module: griffe.Module) -> None:
    function = module["untouched"]

    assert function.docstring
    assert function.docstring.value == "Summary."
    assert str(function.parameters["a"].annotation) == "Annotated[str, object()]"


WORDS = st.text(alphabet="ab: \n", max_size=20)
NAMES = st.sampled_from(["a", "b", "value"])
EXISTING = st.sampled_from(["", "Summary.", "Args:\n    a: By hand.\n\nReturns:\n    Something.\n\nExamples:\n    >>> 1"])
METADATAS = st.builds(
    Metadata,
    params=st.dictionaries(NAMES, WORDS.filter(str.strip)),
    returns=WORDS,
    raises=st.lists(st.tuples(st.sampled_from(["ValueError", "TypeError"]), WORDS)),
)


@pytest.mark.parametrize(
    "metadata",
    [Metadata(returns=": "), Metadata(raises=[("ValueError", "")])],
    ids=["trailing-space", "empty-description"],
)
def test_merge_twice_with_blank_text_changes_nothing(metadata: Metadata) -> None:
    once = GoogleDocstring("").merge(metadata)

    assert GoogleDocstring(once).merge(metadata) == once


@given(EXISTING, METADATAS)
def test_merging_again_never_changes_the_docstring(text: str, metadata: Metadata) -> None:
    once = GoogleDocstring(text).merge(metadata)

    assert GoogleDocstring(once).merge(metadata) == once


@given(EXISTING, METADATAS)
def test_merging_keeps_every_description_and_existing_line(text: str, metadata: Metadata) -> None:
    merged = GoogleDocstring(text).merge(metadata)
    flat = " ".join(merged.split())

    for description in [*metadata.params.values(), metadata.returns, *(d for _, d in metadata.raises)]:
        assert " ".join(description.split()) in flat
    assert all(line in merged.splitlines() for line in text.splitlines())
