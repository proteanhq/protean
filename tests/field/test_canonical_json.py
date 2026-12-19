"""RFC 8785 canonical JSON text, the sort key for a set's items in ``to_dict()``."""

import decimal
from enum import IntEnum

import pytest

from protean.fields.canonical_json import canonical_json


class TestCanonicalJsonStructure:
    def test_object_keys_sort_and_no_whitespace(self):
        assert canonical_json({"b": 1, "a": [10.0, None, "x"]}) == (
            '{"a":[10,null,"x"],"b":1}'
        )

    def test_keys_sort_by_utf16_code_units(self):
        # U+1F600 starts with the surrogate 0xD83D, below 0xE000. Code point
        # order would put U+E000 first.
        private_use = chr(0xE000)
        emoji = chr(0x1F600)
        text = canonical_json({private_use: 1, emoji: 2})
        assert text == "{" + f'"{emoji}":2,"{private_use}":1' + "}"

    def test_nested_objects_sort_at_every_level(self):
        assert canonical_json({"z": {"y": 1, "x": 2}, "a": []}) == (
            '{"a":[],"z":{"x":2,"y":1}}'
        )

    def test_literals(self):
        assert canonical_json([None, True, False]) == "[null,true,false]"

    def test_bool_writes_as_literal_not_integer(self):
        assert canonical_json({"t": True}) == '{"t":true}'


class TestCanonicalJsonNumbers:
    @pytest.mark.parametrize(
        ("value", "text"),
        [
            (-0.0, "0"),
            (0.0, "0"),
            (1e21, "1e+21"),
            (1e20, "100000000000000000000"),
            (1e-7, "1e-7"),
            (0.000001, "0.000001"),
            (2**60, "1152921504606846976"),
            (10.0, "10"),
            (2.5, "2.5"),
            (-2.5, "-2.5"),
            (1.5e-7, "1.5e-7"),
            (123e20, "1.23e+22"),
            (5e-324, "5e-324"),
            (1.7976931348623157e308, "1.7976931348623157e+308"),
            (1e16, "10000000000000000"),
            (0.1, "0.1"),
            (123.456, "123.456"),
        ],
    )
    def test_number_text(self, value, text):
        assert canonical_json(value) == text

    def test_integer_above_2_53_keeps_its_digits(self):
        assert canonical_json(2**53 + 1) == "9007199254740993"

    def test_int_enum_writes_its_digits(self):
        class Level(IntEnum):
            HIGH = 3

        assert canonical_json(Level.HIGH) == "3"

    @pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
    def test_nan_and_infinity_raise(self, value):
        with pytest.raises(ValueError, match="Canonical JSON cannot write"):
            canonical_json(value)


class TestCanonicalJsonStrings:
    def test_escapes(self):
        text = canonical_json("a\nb\x0fé")
        assert text == '"a\\nb\\u000fé"'
        assert "\\u000f" in text
        assert "é" in text

    def test_short_escapes_and_raw_delete(self):
        assert canonical_json('"\\\b\f\r\t\x7f') == '"\\"\\\\\\b\\f\\r\\t\x7f"'


class TestCanonicalJsonRefusals:
    @pytest.mark.parametrize(
        ("value", "type_name"),
        [
            ((1, 2), "tuple"),
            (decimal.Decimal("1.5"), "Decimal"),
            ({1, 2}, "set"),
            (b"x", "bytes"),
        ],
    )
    def test_other_types_raise_naming_the_type(self, value, type_name):
        with pytest.raises(TypeError, match=type_name):
            canonical_json(value)

    def test_non_str_key_raises_naming_the_type(self):
        with pytest.raises(TypeError, match="int"):
            canonical_json({1: "a"})

    def test_nested_refusal_raises(self):
        with pytest.raises(TypeError, match="tuple"):
            canonical_json({"a": [(1,)]})
