"""mypy and pyright give a ``@computed`` value the type its method returns, with no plugin."""

from pathlib import Path

import pytest

from tests.ext.test_typed_dispatch import (
    _MYPY_NO_PLUGIN_CONFIG,
    _MYPY_PLUGIN_CONFIG,
    _run_mypy,
    _run_pyright,
)

FIXTURE = "computed_fields.py"


@pytest.mark.parametrize(
    "config",
    [_MYPY_NO_PLUGIN_CONFIG, _MYPY_PLUGIN_CONFIG],
    ids=["no-plugin", "with-plugin"],
)
def test_mypy(config: Path) -> None:
    revealed, errors = _run_mypy(config, FIXTURE)

    assert errors == []
    assert revealed == ["Decimal", "str | None", "int"]


def test_pyright_reports_an_assignment() -> None:
    _, errors = _run_pyright("computed_assignment.py")

    assert len(errors) == 1
    assert 'Cannot assign to attribute "total" for class "Order"' in errors[0]


def test_pyright() -> None:
    revealed, errors = _run_pyright(FIXTURE)

    assert errors == []
    assert revealed == ["Decimal", "str | None", "int"]
