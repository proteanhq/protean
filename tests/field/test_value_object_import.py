"""``ValueObject`` names the element base, and no field module exports it."""

import importlib

import pytest

import protean
import protean.core.value_object
import protean.fields


@pytest.mark.parametrize("module", ["protean.fields", "protean.fields.embedded"])
def test_a_field_module_has_no_value_object_field(module):
    with pytest.raises(ImportError, match="cannot import name 'ValueObject'"):
        exec(f"from {module} import ValueObject", {})

    assert not hasattr(importlib.import_module(module), "ValueObject")
    assert "ValueObject" not in protean.fields.__all__


def test_the_protean_package_exports_the_base():
    assert "ValueObject" in protean.__all__
    assert protean.ValueObject is protean.core.value_object.ValueObject
