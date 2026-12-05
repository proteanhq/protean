"""The IR type lookup and bound check for a field whose type the IR cannot name."""

from protean.fields import ir_mapping


def test_no_type_unwraps_to_none():
    assert ir_mapping.unwrap_type(None) is None


def test_no_type_resolves_to_string():
    assert ir_mapping.resolve_type_name(None, "standard") == "String"


def test_a_non_numeric_string_bound_has_no_problem():
    # The schema check reports a bound that is not a number.
    assert ir_mapping.bound_problem("abc", "Float") is None
