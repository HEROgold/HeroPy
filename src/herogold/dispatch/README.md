# herogold.dispatch

Functions that pick their implementation from the classes of their arguments.

- `singledispatch` looks at the first argument. It can replace `functools.singledispatch`.
- `multidispatch` looks at all positional arguments, and at the contents of collections such as `list[int]`.

## Example

```python
from herogold.dispatch import multidispatch, singledispatch


@singledispatch
def describe(value: object) -> str:
    return "something"


@describe.register
def _(value: int) -> str:
    return f"the number {value}"


describe(3)  # "the number 3"
describe("x")  # "something"


@multidispatch
def combine(a: object, b: object) -> str:
    return "no rule"


@combine.register
def _(a: int, b: str) -> str:
    return "an int and a str"


@combine.register(list[int], int | None)
def _(a, b):
    return "a list of ints and maybe an int"


combine(1, "a")  # "an int and a str"
combine([1, 2], None)  # "a list of ints and maybe an int"
combine("a", "b")  # "no rule"
```

The most specific rule wins, whatever the registration order. If several rules match and none is the most specific, the call raises a `TypeError`. A rule such as `list[int]` checks the first element only.

## Speed

Times are in nanoseconds on Python 3.12.13 and Windows 10, where each is the best of several rounds. A speedup below 1.0x means that the standard version is faster.

| One argument | `functools` | `herogold.dispatch` | Speedup |
|---|---:|---:|---:|
| Repeated call | 275 | 182 | 1.5x |
| Create and register 5 classes | 8,400 | 5,500 | 1.5x |
| First call with a class | 800 | 600 | 1.3x |
| 1,000 argument classes in turn | 304 | 201 | 1.5x |
| 8,192 argument classes in turn | 406 | 457 | 0.9x |

The standard library has no dispatch on several arguments, so the second table compares with `multidispatch` from the [multimethod](https://pypi.org/project/multimethod/) package.

| Several arguments | `multimethod` | `herogold.dispatch` | Speedup |
|---|---:|---:|---:|
| Repeated call, 1 argument | 740 | 173 | 4.3x |
| Repeated call, 2 arguments | 736 | 204 | 3.6x |
| Repeated call, 10 arguments | 892 | 500 | 1.8x |
| Repeated call, `list[int]` rule | 6,803 | 391 | 17.4x |
| Repeated call, 50 `list[...]` rules | 128,358 | 1,963 | 65.4x |
| Create and register 5 rules | 226,600 | 7,900 | 28.7x |
| First call with subclasses, 50 rules | 31,600 | 1,700 | 18.6x |
| First call, `list[int]` rule | 10,300 | 8,300 | 1.2x |
| 1,000 class pairs in turn | 742 | 227 | 3.3x |
| 8,192 class pairs in turn | 915 | 1,115 | 0.8x |

Each dispatcher remembers the implementation for up to 4,096 classes or combinations of classes. A program that uses more than that at the same time gets the last row of each table.
