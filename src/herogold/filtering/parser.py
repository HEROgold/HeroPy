"""Turn the text of a query into a tree. One scanning pass, then recursive descent."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from .core import And, Condition, Node, Not, Op, Or, QueryError, Schema, SearchText

if TYPE_CHECKING:
    from collections.abc import Iterator

    from .core import Attribute

_EMPTY = And(())
# Longest prefix first, so ">=" is tried before ">".
_PREFIXED = tuple(sorted((o for o in Op if o.prefix), key=lambda o: -len(o.prefix)))


@dataclass(frozen=True, slots=True)
class Token:
    """A word, or one parenthesis, with its position in the query."""

    kind: str  # "word", "(" or ")"
    text: str
    pos: int


def tokenize(query: str) -> Iterator[Token]:
    """Split a query into words and parentheses. Quotes keep spaces inside a word."""
    i, n = 0, len(query)
    while i < n:
        c = query[i]
        if c.isspace():
            i += 1
        elif c in "()":
            yield Token(c, c, i)
            i += 1
        else:
            start, quoted = i, False
            while i < n and (quoted or not (query[i].isspace() or query[i] in "()")):
                if query[i] == '"':
                    quoted = not quoted
                i += 1
            yield Token("word", query[start:i], start)


def _unquote(raw: str) -> tuple[str, bool]:
    if raw.startswith('"'):
        return (raw[1:-1] if len(raw) > 1 and raw.endswith('"') else raw[1:]), True
    return raw, False


class _Parser[M]:
    def __init__(self, schema: Schema[M], query: str) -> None:
        self.schema = schema
        self.tokens = list(tokenize(query))
        self.i = 0

    def peek(self) -> Token | None:
        return self.tokens[self.i] if self.i < len(self.tokens) else None

    def next(self) -> Token:
        tok = self.tokens[self.i]
        self.i += 1
        return tok

    def parse(self) -> Node:
        node = self.or_expr()
        if (tok := self.peek()) is not None:  # only a stray ")" stops or_expr early
            msg = "unexpected ')'"
            raise QueryError(msg, tok.pos)
        return node

    def _at_or(self) -> bool:
        tok = self.peek()
        return tok is not None and tok.kind == "word" and tok.text == "OR"

    def or_expr(self) -> Node:
        parts = [self.and_expr()]
        while self._at_or():
            tok = self.next()
            parts.append(self.and_expr())
            if _EMPTY in (parts[-2], parts[-1]):
                msg = "OR needs a term on both sides"
                raise QueryError(msg, tok.pos)
        return Or(tuple(parts)) if len(parts) > 1 else parts[0]

    def and_expr(self) -> Node:
        parts: list[Node] = []
        while (tok := self.peek()) is not None and tok.kind != ")" and not self._at_or():
            parts.append(self.unary())
        return parts[0] if len(parts) == 1 else And(tuple(parts))

    def group(self, open_tok: Token) -> Node:
        node = self.or_expr()
        if (close := self.peek()) is None or close.kind != ")":
            msg = "missing ')'"
            raise QueryError(msg, open_tok.pos)
        self.next()
        if node == _EMPTY:
            msg = "empty group"
            raise QueryError(msg, open_tok.pos)
        return node

    def unary(self) -> Node:
        tok = self.next()
        if tok.kind == "(":
            return self.group(tok)
        text = tok.text
        body = text.lstrip("-")
        minuses = len(text) - len(body)  # each leading "-" negates once, so "--x" is x again
        if not minuses:
            return self.atom(tok.pos, text)
        if body:
            node = self.atom(tok.pos, body)
        else:
            nxt = self.peek()
            if nxt is None or nxt.kind != "(":
                msg = "'-' needs something to negate"
                raise QueryError(msg, tok.pos)
            node = self.group(self.next())
        for _ in range(minuses):
            node = Not(node)
        return node

    def atom(self, pos: int, text: str) -> Node:
        if text.startswith('"'):  # quoted: always search text, even with a colon inside
            return SearchText(_unquote(text)[0].casefold())
        key, sep, raw = text.partition(":")
        if sep and key.isidentifier():
            if key not in self.schema:
                known = ", ".join(sorted(a.name for a in self.schema))
                msg = f"unknown filter {key!r} (known: {known}); quote it to search for the text"
                raise QueryError(msg, pos)
            return self.qualifier(self.schema[key], raw, pos)
        return SearchText(text.casefold())

    def qualifier(self, attribute: Attribute[M, object], raw: str, pos: int) -> Node:
        value, quoted = _unquote(raw)
        if not value:
            msg = f"{attribute.name}: needs a value"
            raise QueryError(msg, pos)
        if quoted:
            return self.condition(attribute, Op.EQ, value, pos)
        for op in _PREFIXED:
            if value.startswith(op.prefix):
                return self.condition(attribute, op, value[len(op.prefix) :], pos)
        if ".." in value:
            low, _, high = value.partition("..")
            return And(
                (
                    self.condition(attribute, Op.GE, low, pos),
                    self.condition(attribute, Op.LE, high, pos),
                ),
            )
        options = tuple(self.condition(attribute, Op.EQ, v, pos) for v in value.split(","))
        return options[0] if len(options) == 1 else Or(options)

    def condition(self, attribute: Attribute[M, object], op: Op, raw: str, pos: int) -> Condition:
        if op not in attribute.operators:
            allowed = " ".join(o.symbol for o in Op if o in attribute.operators)
            msg = f"{attribute.name}: {op.symbol!r} is not supported (use: {allowed})"
            raise QueryError(msg, pos)
        try:
            value = attribute.parse(raw)
        except (ValueError, TypeError) as exc:
            msg = f"{attribute.name}: invalid value {raw!r} ({exc})"
            raise QueryError(msg, pos) from exc
        return Condition(attribute, op, value)


def parse[M](schema: Schema[M], query: str) -> Node:
    """Parse `query` against `schema`. Raises QueryError for anything the schema rejects."""
    return _Parser(schema, query).parse()
