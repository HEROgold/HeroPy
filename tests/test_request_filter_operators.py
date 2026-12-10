"""RequestFilter and herogold.filtering share one table of comparisons."""

from __future__ import annotations

import operator

import pytest

from herogold.filtering.core import COMPARISONS, Op
from herogold.orm.core.api_model import Operator, RequestFilter

EXPECTED = {
    Operator.eq: operator.eq,
    Operator.ne: operator.ne,
    Operator.gt: operator.gt,
    Operator.ge: operator.ge,
    Operator.lt: operator.lt,
    Operator.le: operator.le,
}


@pytest.mark.parametrize(("name", "func"), EXPECTED.items())
def test_request_filter_uses_the_shared_comparison(name: Operator, func: object) -> None:
    assert RequestFilter._operators[name] is func
    assert COMPARISONS[name.value] is func


def test_the_extra_operators_stay_in_request_filter() -> None:
    assert set(RequestFilter._operators) == set(Operator)
    assert {op.name.lower() for op in Op} <= set(COMPARISONS)
