# Docs from annotations

`herogold.annotations` lets you describe parameters, return values and exceptions in the signature itself. Strings in `Annotated` describe parameters and return values, and `Raises` in the return annotation describes exceptions.

```python
from typing import Annotated

from herogold.annotations import Raises, document


@document
def parse_port(
    text: Annotated[str, "Digits to read the port number from"],
) -> Annotated[int, "A port between 1 and 65535", Raises(ValueError, "If the text isn't a number")]: ...
```

Two tools turn these annotations into `Args:`, `Returns:` and `Raises:` sections. `@document` does it when the module is imported. The Griffe extension does it when you build a documentation site, and it only reads the source. They work independently, so the extension doesn't need the decorator.

`examples/annotated_docs.py` shows both a function without a docstring and one that already has sections.

## When to use `@document`

Use it when something reads `__doc__` from the running program:

- people call `help()` on your functions in a REPL or notebook, or you serve them with pydoc
- your code, or a tool you use, builds help text or tool descriptions from `__doc__` or `inspect.getdoc`

Without the decorator, those readers see only the docstring you wrote by hand, and none of the text in `Annotated`.

## When not to use `@document`

**A framework reads the signature.** The decorator replaces `__signature__` with one that has plain types, so everything else in `Annotated` disappears from it too. FastAPI and Typer read the signature. On a FastAPI route, this parameter is named `search` without the decorator and `q` with it:

```python
q: Annotated[str, "What to find", Query(alias="search")]
```

Leave `@document` off route handlers, CLI commands, dependency-injected functions and anything else that is configured through `Annotated`. This applies as soon as the function has one description or `Raises` anywhere in its signature.

**You only want a documentation site.** Use the Griffe extension described below. It reads the source, so your program does no extra work at import time and its signatures stay as they are.

**You only want editor hovers.** Editors read the source, not the `__doc__` that the program writes when it runs, so the decorator changes nothing there.

**An annotation can't be evaluated when the function is defined.** `@document` evaluates every annotation right away. A name imported under `if TYPE_CHECKING:`, or a class defined further down the module, raises `NameError` at import.

**The function has no descriptions and no `Raises`.** The decorator returns it unchanged.

It is made for functions and methods. Under `@classmethod` or `@staticmethod`, put `@document` closest to `def`.

## Documentation sites

For mkdocstrings in Zensical, or any other build that uses Griffe, install `herogold[docs]` and load the extension in `zensical.toml`:

```toml
[project.plugins.mkdocstrings.handlers.python.options]
docstring_style = "google"
extensions = ["herogold.annotations.docs_extension"]
```

The extension never imports your code, so descriptions must be string literals.
