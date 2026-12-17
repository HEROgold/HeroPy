from __future__ import annotations

import subprocess
import sys

import pytest

from herogold.sentinel import MISSING, create_sentinel


def test_missing_is_falsy_and_unique() -> None:
    assert not MISSING
    assert bool(MISSING) is False
    assert (object() == MISSING) is False
    assert (object() != MISSING) is False
    assert (MISSING == MISSING) is False
    assert (MISSING != MISSING) is False
    assert repr(MISSING) == "MISSING"
    assert hash(MISSING) == 0

    # Attribute interaction should never raise and always yield None.
    assert MISSING.any_attribute is None

    fresh = type(MISSING)()
    assert fresh is not MISSING
    assert not fresh
    assert (fresh == MISSING) is False
    assert (fresh != MISSING) is False


@pytest.mark.skipif(sys.version_info < (3, 15), reason="deprecated since Python 3.15")
def test_create_sentinel_warns_its_caller() -> None:
    with pytest.warns(DeprecationWarning, match="builtins.sentinel") as caught:
        create_sentinel()

    assert caught[0].filename == __file__


@pytest.mark.skipif(sys.version_info >= (3, 15), reason="deprecated since Python 3.15")
@pytest.mark.filterwarnings("error")
def test_create_sentinel_does_not_warn_before_its_replacement_exists() -> None:
    assert not create_sentinel()


def test_the_library_does_not_use_its_own_deprecated_sentinel() -> None:
    code = "import herogold.orm.core.utils, herogold.logic.trigger"
    subprocess.run([sys.executable, "-W", "error:create_sentinel:DeprecationWarning", "-c", code], check=True)  # noqa: S603  # the command is fixed
