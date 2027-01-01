"""The IR type lookup and bound check for a field whose type the IR cannot name."""

from enum import Enum
from typing import Any

import pytest

from protean.fields import ir_mapping


def test_no_type_unwraps_to_none():
    assert ir_mapping.unwrap_type(None) is None


def test_no_type_resolves_to_string():
    assert ir_mapping.resolve_type_name(None, "standard") == "String"


@pytest.mark.parametrize(
    ("value", "name"),
    [(3, "Integer"), (1.5, "Float"), (True, "Boolean"), ("a", "String")],
)
def test_a_listed_none_leaves_the_type_of_the_other_values(value: Any, name: str):
    level = Enum("level", {"UNSET": None, "SET": value})

    assert ir_mapping.value_type_name(ir_mapping.literal_type((None, value))) == name
    assert ir_mapping.value_type_name(level) == name


def test_a_non_numeric_string_bound_has_no_problem():
    # The schema check reports a bound that is not a number.
    assert ir_mapping.bound_problem("abc", "Float") is None
