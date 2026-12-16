# herogold.dispatch

Functions that pick their implementation from the classes of their arguments.

- `fast_singledispatch` looks at the first argument. It has the interface of `functools.singledispatch`.
- `fast_multidispatch` looks at all positional arguments, and at the contents of collections such as `list[int]`.

## Example

```python
from herogold.dispatch import fast_multidispatch, fast_singledispatch


@fast_singledispatch
def describe(value: object) -> str:
    return "something"


@describe.register
def _(value: int) -> str:
    return f"the number {value}"


describe(3)    # "the number 3"
describe("x")  # "something"


@fast_multidispatch
def combine(a: object, b: object) -> str:
    return "no rule"


@combine.register
def _(a: int, b: str) -> str:
    return "an int and a str"


@combine.register(list[int], int | None)
def _(a, b):
    return "a list of ints and maybe an int"


combine(1, "a")        # "an int and a str"
combine([1, 2], None)  # "a list of ints and maybe an int"
combine("a", "b")      # "no rule"
```

The most specific rule wins, whatever the registration order. If several rules match and none is the most specific, the call raises a `TypeError`. A rule such as `list[int]` checks the first element only.

## Speed

Times are in nanoseconds on Python 3.12.13 and Windows 10, where each is the best of several rounds. A speedup below 1.0x means that the standard version is faster. Run `uv run examples/dispatch_benchmark.py` to measure it yourself.

| One argument | `functools.singledispatch` | `fast_singledispatch` | Speedup |
|---|---:|---:|---:|
| Repeated call | 253 | 168 | 1.5x |
| Create and register 5 classes | 8,100 | 5,200 | 1.6x |
| First call with a class | 700 | 600 | 1.2x |
| 1,000 argument classes in turn | 299 | 186 | 1.6x |
| 8,192 argument classes in turn | 374 | 417 | 0.9x |

The standard library has no dispatch on several arguments, so the second table compares with `multidispatch` from the [multimethod](https://pypi.org/project/multimethod/) package.

| Several arguments | `multimethod.multidispatch` | `fast_multidispatch` | Speedup |
|---|---:|---:|---:|
| Repeated call, 1 argument | 704 | 172 | 4.1x |
| Repeated call, 2 arguments | 714 | 196 | 3.6x |
| Repeated call, 10 arguments | 802 | 471 | 1.7x |
| Repeated call, `list[int]` rule | 6,006 | 370 | 16.2x |
| Repeated call, 50 `list[...]` rules | 102,534 | 2,207 | 46.4x |
| Create and register 5 rules | 158,200 | 5,400 | 29.3x |
| First call with subclasses, 50 rules | 25,200 | 1,900 | 13.3x |
| First call, `list[int]` rule | 9,300 | 9,700 | 1.0x |
| 1,000 class pairs in turn | 705 | 210 | 3.4x |
| 8,192 class pairs in turn | 836 | 1,112 | 0.8x |

Each dispatcher remembers the implementation for up to 4,096 classes or combinations of classes. A program that uses more than that at the same time gets the last row of each table.
