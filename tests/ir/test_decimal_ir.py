from __future__ import annotations

import decimal
import json
import math
import re
from typing import Any, Literal

import jsonschema
import pytest

from protean import Aggregate, Domain
from protean._deprecation import RemovedInProtean021Warning
from protean.exceptions import ValidationError
from protean.fields import Custom, field
from protean.ir import SCHEMA_PATH
from protean.ir.builder import IRBuilder
from protean.ir.constants import canonical_ir
from protean.ir.diff import _AVRO_CHANGE_SAFETY, classify_changes, diff_ir
from protean.ir.generators.avro import generate_avro_schema
from protean.ir.generators.protobuf import generate_proto_schema
from protean.ir.generators.schema import DECIMAL_PATTERN, generate_element_schema
from tests.ir.support.type_namespace import field_namespace

pytestmark = pytest.mark.no_test_domain

_V020_SCHEMA = SCHEMA_PATH.parent.parent / "v0.2.0" / "schema.json"


def _build(event_sourced: bool = False, **fields: Any) -> dict[str, Any]:
    """Build the IR of a domain with one aggregate ``Account`` holding *fields*.

    Each field is an annotation, or an ``(annotation, value)`` pair.
    """
    domain = Domain(name="Decimals")
    try:
        domain.register(
            type(
                "Account",
                (Aggregate,),
                {"__module__": __name__, **field_namespace(fields)},
                event_sourced=event_sourced,
            )
        )
        domain.init(traverse=False)
        return IRBuilder(domain).build()
    finally:
        domain.close()


def _aggregate(ir: dict[str, Any]) -> dict[str, Any]:
    clusters = list(ir["clusters"].values())
    assert len(clusters) == 1
    return clusters[0]["aggregate"]


def _field(ir: dict[str, Any], name: str) -> dict[str, Any]:
    return _aggregate(ir)["fields"][name]


def _build_shape(nullable: bool = True, **shape: int) -> dict[str, Any]:
    """Build the IR of a ``Decimal`` field ``x`` that records only the keys in *shape*.

    An IR file written before ``precision`` and ``scale`` came together can
    record one of them. No declaration can, so the built entry is edited.
    """
    if nullable:
        declared = (decimal.Decimal | None, field(precision=19, scale=4, default=None))
    else:
        declared = (decimal.Decimal, field(precision=19, scale=4))
    ir = _build(x=declared)
    entry = _field(ir, "x")
    del entry["precision"], entry["scale"]
    entry.update(shape)
    return ir


class TestBuilder:
    def test_precision_and_scale_are_recorded(self):
        ir = _build(
            x=(decimal.Decimal | None, field(precision=19, scale=4, default=None)),
            y=(float | None, None),
        )

        assert _field(ir, "x") == {
            "kind": "standard",
            "type": "Decimal",
            "precision": 19,
            "scale": 4,
            "nullable": True,
        }
        assert _field(ir, "y") == {
            "kind": "standard",
            "type": "Float",
            "nullable": True,
        }
        jsonschema.validate(ir, json.loads(SCHEMA_PATH.read_text()))

    def test_decimal_default_is_recorded_as_a_string(self):
        ir = _build(
            x=(
                decimal.Decimal,
                field(precision=19, scale=4, default=decimal.Decimal("1.23")),
            )
        )

        assert _field(ir, "x")["default"] == "1.23"
        jsonschema.validate(ir, json.loads(SCHEMA_PATH.read_text()))

        element = _aggregate(ir)
        prop = generate_element_schema(element)["properties"]["x"]
        assert prop["default"] == "1.23"
        jsonschema.validate(prop["default"], prop)

    @pytest.mark.parametrize(
        ("spec", "expected"),
        [
            (
                (decimal.Decimal | None, None),
                {"kind": "standard", "type": "Decimal", "nullable": True},
            ),
            (
                (decimal.Decimal | None, field(precision=10, scale=0, default=None)),
                {
                    "kind": "standard",
                    "type": "Decimal",
                    "precision": 10,
                    "scale": 0,
                    "nullable": True,
                },
            ),
            (
                Custom(decimal.Decimal),
                {"kind": "standard", "type": "Decimal", "nullable": True},
            ),
        ],
        ids=["bare-decimal", "zero-scale", "custom-decimal"],
    )
    def test_decimal_records_only_the_keys_it_declares(self, spec, expected):
        ir = _build(x=spec)

        assert _field(ir, "x") == expected

    def test_other_numeric_and_string_fields_carry_no_precision(self):
        ir = _build(
            f=(float | None, field(max_value=10, default=None)),
            s=(str | None, field(max_length=20, default=None)),
        )

        for name in ("f", "s"):
            entry = _field(ir, name)
            assert entry["type"] in ("Float", "String")
            assert "precision" not in entry
            assert "scale" not in entry

    def test_python_type_name_names_decimal(self):
        class Money(decimal.Decimal):
            pass

        # The ``__name__`` fallback gives the same string as the map entry, so
        # this pins the result, and that a subclass is not matched as Decimal.
        assert IRBuilder._python_type_name(Money) == "Money"
        assert IRBuilder._python_type_name(decimal.Decimal) == "Decimal"

    def test_list_of_decimals_has_decimal_content_type(self):
        ir = _build(prices=(list[decimal.Decimal], field(default_factory=list)))

        assert _field(ir, "prices")["content_type"] == "Decimal"


def _validate(ir: dict[str, Any]) -> None:
    jsonschema.validate(ir, json.loads(SCHEMA_PATH.read_text()))
    json.dumps(ir)


class AccountWithDecimalBounds(Aggregate):
    x: decimal.Decimal | None = field(
        min_value=decimal.Decimal("0.01"),
        max_value=decimal.Decimal("999.99"),
        default=None,
    )


class TestDecimalBounds:
    def test_to_ir_writes_decimal_bounds_on_a_decimal_field_as_strings(self):
        domain = Domain(name="Decimals")
        try:
            domain.register(AccountWithDecimalBounds)
            domain.init(traverse=False)

            ir = domain.to_ir()
        finally:
            domain.close()

        entry = _field(ir, "x")
        assert entry["min_value"] == "0.01"
        assert entry["max_value"] == "999.99"
        assert type(entry["min_value"]) is str
        assert type(entry["max_value"]) is str
        _validate(ir)

    @pytest.mark.parametrize(
        ("key", "written"),
        [("min_value", "0.010"), ("max_value", "1E+2")],
        ids=["trailing-zero", "exponent-form"],
    )
    def test_decimal_bound_keeps_its_written_form(self, key, written):
        ir = _build(
            x=(
                decimal.Decimal | None,
                field(**{key: decimal.Decimal(written)}, default=None),
            )
        )

        assert _field(ir, "x")[key] == written
        _validate(ir)

    @pytest.mark.parametrize(
        ("value", "expected"),
        [(decimal.Decimal("0.5"), 0.5), (decimal.Decimal(2), 2.0)],
        ids=["fractional", "integral"],
    )
    def test_decimal_bound_on_a_float_field_is_a_float(self, value, expected):
        ir = _build(x=(float | None, field(min_value=value, default=None)))

        bound = _field(ir, "x")["min_value"]
        assert bound == expected
        assert type(bound) is float
        _validate(ir)

    def test_integral_decimal_bound_on_an_integer_field_is_an_int(self):
        ir = _build(x=(int | None, field(max_value=decimal.Decimal(10), default=None)))

        bound = _field(ir, "x")["max_value"]
        assert bound == 10
        assert type(bound) is int
        _validate(ir)

    @pytest.mark.parametrize(
        ("value", "expected"),
        [("10.5", 10.5), ("Infinity", float("inf")), ("NaN", None)],
    )
    def test_non_integral_decimal_bound_for_an_integer_type_is_a_float(
        self, value, expected
    ):
        # An Integer field rejects an infinite or NaN bound when it is
        # declared, so the helper is exercised directly.
        bound = IRBuilder._ir_bound(decimal.Decimal(value), "Integer")

        assert type(bound) is float
        if expected is None:
            assert math.isnan(bound)
        else:
            assert bound == expected

    @pytest.mark.parametrize(
        ("spec", "key", "expected"),
        [
            ((int | None, field(min_value=0, default=None)), "min_value", 0),
            ((float | None, field(max_value=1.5, default=None)), "max_value", 1.5),
            ((float | None, field(min_value=2, default=None)), "min_value", 2),
            (
                (decimal.Decimal | None, field(min_value=0, default=None)),
                "min_value",
                0,
            ),
            (
                (decimal.Decimal | None, field(max_value=2.5, default=None)),
                "max_value",
                2.5,
            ),
        ],
    )
    def test_int_and_float_bounds_are_unchanged(self, spec, key, expected):
        ir = _build(x=spec)

        bound = _field(ir, "x")[key]
        assert bound == expected
        assert type(bound) is type(expected)
        _validate(ir)

    @pytest.mark.parametrize(
        ("key", "written"),
        [("min_value", "1.50"), ("max_value", "9.90")],
    )
    def test_custom_decimal_field_writes_its_bound_as_a_string(self, key, written):
        ir = _build(x=Custom(decimal.Decimal, **{key: decimal.Decimal(written)}))

        entry = _field(ir, "x")
        assert entry["kind"] == "standard"
        assert entry["type"] == "Decimal"
        assert entry[key] == written
        _validate(ir)

    def test_string_bound_on_an_integer_field_is_written_as_an_int(self):
        ir = _build(
            x=(int | None, field(min_value="5", default=None)),
            y=Custom(int, max_value="7"),
        )

        assert _field(ir, "x")["min_value"] == 5
        assert type(_field(ir, "x")["min_value"]) is int
        assert _field(ir, "y")["kind"] == "standard"
        assert _field(ir, "y")["max_value"] == 7
        assert type(_field(ir, "y")["max_value"]) is int
        _validate(ir)

    def test_string_bound_on_a_float_type_is_written_as_a_float(self):
        # A Float field rejects a string bound when it is declared, so the
        # helper is exercised directly.
        bound = IRBuilder._ir_bound("2.5", "Float")

        assert bound == 2.5
        assert type(bound) is float

    def test_non_numeric_string_bound_on_an_integer_type_is_left_as_is(self):
        assert IRBuilder._ir_bound("abc", "Integer") == "abc"

    def test_string_bound_on_a_decimal_field_stays_a_string(self):
        ir = _build(x=(decimal.Decimal | None, field(min_value="0.01", default=None)))

        assert _field(ir, "x")["min_value"] == "0.01"
        _validate(ir)

    @pytest.mark.parametrize(
        "ir_type", ["String", "Integer", "Float", "Boolean", "Date", "DateTime"]
    )
    @pytest.mark.parametrize("key", ["min_value", "max_value"])
    def test_schema_rejects_a_string_bound_on_a_non_decimal_field(self, ir_type, key):
        ir = _build(x=(int | None, field(min_value=1, max_value=2, default=None)))
        entry = _field(ir, "x")
        entry["type"] = ir_type
        entry[key] = "5"

        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(ir, json.loads(SCHEMA_PATH.read_text()))

    def test_generator_writes_numeric_minimum_and_maximum_for_non_decimal_fields(
        self,
    ):
        ir = _build(
            f=(float, field(min_value=decimal.Decimal("0.5"))),
            i=(int, field(max_value=decimal.Decimal(10))),
            d=(
                decimal.Decimal,
                field(
                    min_value=decimal.Decimal("0.01"), max_value=decimal.Decimal("9.99")
                ),
            ),
        )

        props = generate_element_schema(_aggregate(ir))["properties"]
        assert props["f"]["minimum"] == 0.5
        assert props["i"]["maximum"] == 10
        assert type(props["i"]["maximum"]) is int
        assert props["d"]["type"] == "string"
        assert "minimum" not in props["d"]
        assert "maximum" not in props["d"]

    @pytest.mark.parametrize("bad", [True, {"value": "1"}, ["1"]])
    def test_schema_rejects_a_bound_that_is_neither_number_nor_string(self, bad):
        ir = _build(
            x=(
                decimal.Decimal | None,
                field(min_value=decimal.Decimal(1), default=None),
            )
        )
        _field(ir, "x")["min_value"] = bad

        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(ir, json.loads(SCHEMA_PATH.read_text()))

    @pytest.mark.parametrize(
        ("spec", "expected"),
        [
            ((float | None, field(max_value=1.5, default=None)), 1.5),
            (
                (
                    float | None,
                    field(max_value=decimal.Decimal("1E+300"), default=None),
                ),
                1e300,
            ),
            (
                (int | None, field(max_value=decimal.Decimal("1E+300"), default=None)),
                10**300,
            ),
            (
                (
                    decimal.Decimal | None,
                    field(max_value=decimal.Decimal("1E+10000"), default=None),
                ),
                "1E+10000",
            ),
        ],
    )
    def test_finite_bound_is_written_as_strict_json(self, spec, expected):
        ir = _build(x=spec)

        bound = _field(ir, "x")["max_value"]
        assert bound == expected
        assert type(bound) is type(expected)
        json.dumps(canonical_ir(ir), allow_nan=False)
        _validate(ir)


_D = decimal.Decimal


class TestCheckMatchesTheIR:
    """A field accepts a bound only when the IR writes it as strict JSON."""

    @pytest.mark.parametrize(
        "fields",
        [
            pytest.param(
                lambda: {
                    "x": (
                        decimal.Decimal | None,
                        field(choices=[1, 2], max_value=_D("1E+5000"), default=None),
                    )
                },
                id="integer-choices",
            ),
            pytest.param(
                lambda: {
                    "x": (
                        decimal.Decimal | None,
                        field(choices=[0.5, 1.5], max_value=_D("1E+400"), default=None),
                    )
                },
                id="float-choices",
            ),
            pytest.param(
                lambda: {"x": Custom(Literal["a", 1], max_value=_D("1E+400"))},
                id="string-literal",
            ),
        ],
    )
    def test_a_bound_the_ir_cannot_write_raises(self, fields):
        with pytest.raises(ValidationError):
            _build(**fields())

    @pytest.mark.parametrize(
        ("fields", "expected"),
        [
            (
                lambda: {
                    "x": (
                        int | None,
                        field(choices=[1, 2], max_value=_D("1E+400"), default=None),
                    )
                },
                10**400,
            ),
            (
                lambda: {"x": Custom(Literal[1, 2], max_value=_D("1E+400"))},
                10**400,
            ),
            (lambda: {"x": (int | None, field(max_value=_D("1E+400")))}, 10**400),
            (lambda: {"x": (int | None, field(max_value="100", default=None))}, 100),
        ],
        ids=[
            "integer-choices",
            "integer-literal",
            "optional-int",
            "string",
        ],
    )
    def test_an_accepted_bound_is_written_as_strict_json(self, fields, expected):
        ir = _build(**fields())

        bound = _field(ir, "x")["max_value"]
        assert bound == expected
        assert type(bound) is type(expected)
        json.dumps(canonical_ir(ir), allow_nan=False)


class TestSchemaValidation:
    def test_string_precision_fails_validation(self):
        ir = _build(
            x=(decimal.Decimal | None, field(precision=19, scale=4, default=None))
        )
        _field(ir, "x")["precision"] = "19"

        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(ir, json.loads(SCHEMA_PATH.read_text()))

    def test_previous_schema_rejects_the_decimal_type(self):
        ir = _build(x=(decimal.Decimal | None, None))
        ir["ir_version"] = "0.2.0"

        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(ir, json.loads(_V020_SCHEMA.read_text()))


class Wallet(Aggregate):
    amount: decimal.Decimal | None = None


class TestJsonSchemaGenerator:
    def test_numeric_bounds_are_left_off_a_decimal(self):
        ir = _build(x=(decimal.Decimal, field(min_value=0, max_value=100)))
        assert _field(ir, "x")["max_value"] == 100

        prop = generate_element_schema(_aggregate(ir))["properties"]["x"]

        assert "maximum" not in prop
        assert "minimum" not in prop

    @pytest.mark.parametrize(
        ("shape", "expected"),
        [
            ({"precision": 19, "scale": 4}, {"x-precision": 19, "x-scale": 4}),
            ({}, {}),
            ({"precision": 10}, {"x-precision": 10}),
            ({"scale": 2}, {"x-scale": 2}),
        ],
        ids=["precision-and-scale", "bare", "precision-only", "scale-only"],
    )
    def test_each_shape_key_in_the_ir_is_written(self, shape, expected):
        ir = _build_shape(nullable=False, **shape)

        prop = generate_element_schema(_aggregate(ir))["properties"]["x"]

        assert prop == {"pattern": DECIMAL_PATTERN, "type": "string", **expected}

    def test_a_numeric_default_is_written_as_a_string(self):
        ir = _build(x=(decimal.Decimal, field(precision=19, scale=4, default=0)))
        assert _field(ir, "x")["default"] == 0

        prop = generate_element_schema(_aggregate(ir))["properties"]["x"]

        assert prop["default"] == "0"
        jsonschema.validate(prop["default"], prop)

    def test_a_float_default_stays_a_number(self):
        ir = _build(x=(float, 1.5))

        prop = generate_element_schema(_aggregate(ir))["properties"]["x"]

        assert prop["default"] == 1.5

    def test_list_items_use_the_decimal_mapping(self):
        ir = _build(prices=list[decimal.Decimal])

        prop = generate_element_schema(_aggregate(ir))["properties"]["prices"]

        assert prop["items"] == {"pattern": DECIMAL_PATTERN, "type": "string"}

    @pytest.mark.parametrize(
        "value",
        ["12.5000", "-3.25", "0", "0.00", "100", "1E+2", "0E-8", "-1.5E-7"],
    )
    def test_pattern_accepts_what_the_payload_encoder_writes(self, value):
        domain = Domain(name="Payload")
        try:
            domain.register(Wallet)

            domain.init(traverse=False)
            with domain.domain_context():
                payload = Wallet(amount=decimal.Decimal(value)).to_dict()

            encoded = payload["amount"]
            assert encoded == str(decimal.Decimal(value))
            assert re.fullmatch(DECIMAL_PATTERN, encoded)
        finally:
            domain.close()

    @pytest.mark.parametrize("value", ["abc", "1.", ".5", "1,000", "NaN", ""])
    def test_pattern_rejects_non_numbers(self, value):
        assert re.fullmatch(DECIMAL_PATTERN, value) is None


class TestAvroGenerator:
    def _avro_field(self, ir: dict[str, Any], name: str) -> Any:
        fields = generate_avro_schema(_aggregate(ir))["fields"]
        matches = [f for f in fields if f["name"] == name]
        assert len(matches) == 1
        return matches[0]["type"]

    def test_decimal_with_precision_uses_the_logical_type(self):
        ir = _build(x=(decimal.Decimal, field(precision=19, scale=4)))

        assert self._avro_field(ir, "x") == {
            "type": "bytes",
            "logicalType": "decimal",
            "precision": 19,
            "scale": 4,
        }

    def test_scale_defaults_to_zero(self):
        ir = _build_shape(nullable=False, precision=5)

        assert self._avro_field(ir, "x") == {
            "type": "bytes",
            "logicalType": "decimal",
            "precision": 5,
            "scale": 0,
        }

    @pytest.mark.parametrize(
        "shape",
        [{"precision": 2, "scale": 4}, {"precision": 0}, {"scale": 2}],
        ids=["scale-above-precision", "zero-precision", "no-precision"],
    )
    def test_a_shape_avro_cannot_hold_is_a_string(self, shape):
        ir = _build_shape(nullable=False, **shape)

        assert self._avro_field(ir, "x") == "string"

    def test_optional_decimal_is_wrapped_in_a_null_union(self):
        ir = _build(
            x=(decimal.Decimal | None, field(precision=19, scale=4, default=None))
        )

        assert self._avro_field(ir, "x") == [
            "null",
            {"type": "bytes", "logicalType": "decimal", "precision": 19, "scale": 4},
        ]

    def test_list_of_decimals_has_string_items(self):
        ir = _build(prices=list[decimal.Decimal])

        assert self._avro_field(ir, "prices") == {"type": "array", "items": "string"}

    def _avro_entry(self, **field_spec: Any) -> dict[str, Any]:
        # The builder drops ``required`` from a field with a default, so the
        # required-with-default shape is written out by hand.
        element = {
            "name": "Account",
            "fqn": "accounts.Account",
            "fields": {
                "x": {"kind": "standard", "type": "Decimal", "required": True}
                | field_spec
            },
        }
        return generate_avro_schema(element)["fields"][0]

    @pytest.mark.parametrize(
        "default, scale, expected",
        [
            (0, 4, "\x00"),
            (1.5, 4, "\x3a\x98"),
            (128, 0, "\x00\x80"),
            (-1, 0, "\xff"),
            (-129, 0, "\xff\x7f"),
            ("1.23", 4, "\x30\x0c"),
            ("0E+1000000000", 4, "\x00"),
            ("0E-1000000000", 4, "\x00"),
        ],
    )
    def test_default_is_encoded_as_decimal_bytes(self, default, scale, expected):
        entry = self._avro_entry(precision=19, scale=scale, default=default)

        assert entry["default"] == expected
        unscaled = int.from_bytes(expected.encode("latin-1"), "big", signed=True)
        assert decimal.Decimal(unscaled).scaleb(-scale) == decimal.Decimal(str(default))

    def test_default_wider_than_the_decimal_context_is_encoded_exactly(self):
        default = "123456789012345678901234567890.1234"
        entry = self._avro_entry(precision=34, scale=4, default=default)

        unscaled = int.from_bytes(
            entry["default"].encode("latin-1"), "big", signed=True
        )
        assert unscaled == 1234567890123456789012345678901234

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"precision": 5, "scale": 1, "default": 1.25},
            {"precision": 3, "scale": 2, "default": 10},
            {"precision": 5, "scale": 1, "default": None},
            {"precision": 5, "scale": 1, "default": "abc"},
            {"precision": 5, "scale": 1, "default": "Infinity"},
            {"precision": 5, "scale": 1, "default": "1E+1000000000"},
            {"precision": 5, "scale": 1, "default": "1E-1000000000"},
        ],
        ids=[
            "more-digits-than-scale",
            "more-digits-than-precision",
            "null",
            "not-a-number",
            "infinite",
            "huge-exponent",
            "huge-negative-exponent",
        ],
    )
    def test_default_the_decimal_type_cannot_hold_is_left_off(self, kwargs):
        assert "default" not in self._avro_entry(**kwargs)

    def test_default_of_a_string_decimal_is_a_string(self):
        entry = self._avro_entry(default=0)

        assert entry["type"] == "string"
        assert entry["default"] == "0"


class TestProtobufGenerator:
    def test_decimal_is_a_string(self):
        ir = _build(x=(decimal.Decimal, field(precision=19, scale=4)))

        with pytest.warns(RemovedInProtean021Warning):
            proto = generate_proto_schema(_aggregate(ir))

        assert re.search(r"^\s*string x = \d+;$", proto, re.MULTILINE), proto


def _report(left: dict[str, Any], right: dict[str, Any]):
    return classify_changes(diff_ir(left, right), left, right)


def _kinds(changes: list[Any]) -> list[str]:
    return [c.change_type for c in changes]


class TestDiff:
    def test_float_to_decimal_is_a_breaking_type_change(self):
        report = _report(
            _build(x=(float | None, None)),
            _build(
                x=(decimal.Decimal | None, field(precision=19, scale=4, default=None))
            ),
        )

        assert _kinds(report.breaking_changes) == ["field_type_changed"]
        assert report.safe_changes == []
        change = report.breaking_changes[0]
        assert change.message == (
            "Field 'x' type changed from 'Float' to 'Decimal' "
            f"in AGGREGATE '{change.element_fqn}'"
        )

    def test_raising_precision_is_a_safe_widening(self):
        report = _report(
            _build(
                x=(decimal.Decimal | None, field(precision=10, scale=2, default=None))
            ),
            _build(
                x=(decimal.Decimal | None, field(precision=19, scale=2, default=None))
            ),
        )

        assert report.breaking_changes == []
        assert _kinds(report.safe_changes) == ["field_precision_widened"]
        change = report.safe_changes[0]
        assert change.message == (
            "Field 'x' precision widened (precision from 10 to 19) "
            f"in AGGREGATE '{change.element_fqn}'"
        )
        assert report.avro_verdict == "NONE"
        assert _AVRO_CHANGE_SAFETY["field_precision_widened"] == (False, False)

    def test_removing_precision_is_a_safe_widening(self):
        report = _report(
            _build(
                x=(decimal.Decimal | None, field(precision=10, scale=2, default=None))
            ),
            _build_shape(scale=2),
        )

        assert report.breaking_changes == []
        assert _kinds(report.safe_changes) == ["field_precision_widened"]
        assert "(precision from 10 to unset)" in report.safe_changes[0].message

    @pytest.mark.parametrize(
        ("left", "right", "delta"),
        [
            (
                {"precision": 19, "scale": 2},
                {"precision": 10, "scale": 2},
                "precision from 19 to 10",
            ),
            (
                {"precision": 19, "scale": 2},
                {"precision": 19, "scale": 4},
                "scale from 2 to 4",
            ),
            (
                {"scale": 2},
                {"precision": 19, "scale": 2},
                "precision from unset to 19",
            ),
            ({"precision": 19, "scale": 2}, {"precision": 19}, "scale from 2 to unset"),
            # Widening precision does not excuse a scale change made with it.
            (
                {"precision": 10, "scale": 2},
                {"precision": 19, "scale": 4},
                "precision from 10 to 19, scale from 2 to 4",
            ),
            (
                {"precision": 10, "scale": 2},
                {"scale": 4},
                "precision from 10 to unset, scale from 2 to 4",
            ),
            (
                {},
                {"precision": 19, "scale": 2},
                "precision from unset to 19, scale from unset to 2",
            ),
            (
                {"precision": 19, "scale": 2},
                {},
                "precision from 19 to unset, scale from 2 to unset",
            ),
        ],
        ids=[
            "narrowed",
            "scale-changed",
            "precision-added",
            "scale-removed",
            "widened-with-scale-change",
            "removed-with-scale-change",
            "both-added",
            "both-removed",
        ],
    )
    def test_other_shape_changes_are_breaking(self, left, right, delta):
        report = _report(_build_shape(**left), _build_shape(**right))

        assert _kinds(report.breaking_changes) == ["field_type_changed"]
        assert report.safe_changes == []
        change = report.breaking_changes[0]
        assert change.message == (
            f"Field 'x' Decimal shape changed ({delta}) "
            f"in AGGREGATE '{change.element_fqn}'"
        )

    def test_unchanged_decimal_reports_nothing(self):
        report = _report(
            _build(
                x=(decimal.Decimal | None, field(precision=19, scale=4, default=None))
            ),
            _build(
                x=(decimal.Decimal | None, field(precision=19, scale=4, default=None))
            ),
        )

        assert report.breaking_changes == []
        assert report.safe_changes == []

    def test_a_bound_change_on_a_decimal_is_not_a_shape_change(self):
        report = _report(
            _build(
                x=(
                    decimal.Decimal | None,
                    field(precision=19, scale=4, max_value=10, default=None),
                )
            ),
            _build(
                x=(
                    decimal.Decimal | None,
                    field(precision=19, scale=4, max_value=20, default=None),
                )
            ),
        )

        assert report.breaking_changes == []
        assert _kinds(report.safe_changes) == ["field_check_loosened"]

    @pytest.mark.parametrize(
        ("renamed", "delta"),
        [
            ({"precision": 10, "scale": 2}, "precision from 19 to 10"),
            ({"precision": 19, "scale": 4}, "scale from 2 to 4"),
        ],
        ids=["narrows-precision", "changes-scale"],
    )
    def test_rename_with_a_breaking_shape_change_is_breaking(self, renamed, delta):
        report = _report(
            _build(
                event_sourced=True,
                x=(decimal.Decimal | None, field(precision=19, scale=2, default=None)),
            ),
            _build(
                event_sourced=True,
                amount=(
                    decimal.Decimal | None,
                    field(renamed_from="x", **renamed, default=None),
                ),
            ),
        )

        assert _kinds(report.breaking_changes) == ["field_type_changed"]
        assert "field_renamed" not in _kinds(report.safe_changes)
        assert f"({delta})" in report.breaking_changes[0].message

    def test_rename_of_a_saved_field_reports_the_shape_and_the_stored_name(self):
        report = _report(
            _build(
                x=(decimal.Decimal | None, field(precision=19, scale=2, default=None))
            ),
            _build(
                amount=(
                    decimal.Decimal | None,
                    field(precision=10, scale=2, renamed_from="x", default=None),
                )
            ),
        )

        assert _kinds(report.breaking_changes) == [
            "field_type_changed",
            "stored_name_changed",
        ]
        assert report.safe_changes == []

    def test_rename_that_widens_precision_reports_both(self):
        report = _report(
            _build(
                event_sourced=True,
                x=(decimal.Decimal | None, field(precision=10, scale=2, default=None)),
            ),
            _build(
                event_sourced=True,
                amount=(
                    decimal.Decimal | None,
                    field(precision=19, scale=2, renamed_from="x", default=None),
                ),
            ),
        )

        assert report.breaking_changes == []
        assert sorted(_kinds(report.safe_changes)) == [
            "field_precision_widened",
            "field_renamed",
        ]

    def test_rename_that_keeps_the_shape_is_a_plain_rename(self):
        report = _report(
            _build(
                event_sourced=True,
                x=(decimal.Decimal | None, field(precision=19, scale=2, default=None)),
            ),
            _build(
                event_sourced=True,
                amount=(
                    decimal.Decimal | None,
                    field(precision=19, scale=2, renamed_from="x", default=None),
                ),
            ),
        )

        assert report.breaking_changes == []
        assert _kinds(report.safe_changes) == ["field_renamed"]


def _contract_ir(fields: dict[str, Any]) -> dict[str, Any]:
    return {
        "clusters": {},
        "projections": {},
        "flows": {"domain_services": {}, "process_managers": {}, "subscribers": {}},
        "contracts": {
            "events": [
                {
                    "fqn": "app.Paid",
                    "type": "App.Paid.v1",
                    "fields": fields,
                }
            ]
        },
        "diagnostics": [],
        "domain": {"name": "Test"},
    }


def _decimal(**extra: Any) -> dict[str, Any]:
    return {"kind": "standard", "type": "Decimal", **extra}


class TestPublishedContractDiff:
    def test_rename_with_a_breaking_shape_change_is_breaking(self):
        contracts = diff_ir(
            _contract_ir({"amt": _decimal(precision=19, scale=2)}),
            _contract_ir(
                {"total": _decimal(precision=19, scale=4, renamed_from=["amt"])}
            ),
        )["contracts"]

        assert contracts.get("renamed_fields", []) == []
        breaking = contracts["breaking_changes"]
        assert [b["type"] for b in breaking] == ["contract_field_type_changed"]
        assert breaking[0]["message"] == (
            "Field 'amt' renamed to 'total' with a Decimal shape change "
            "(scale from 2 to 4) in published event 'App.Paid.v1'"
        )

    def test_rename_that_widens_precision_is_a_rename(self):
        contracts = diff_ir(
            _contract_ir({"amt": _decimal(precision=10, scale=2)}),
            _contract_ir(
                {"total": _decimal(precision=19, scale=2, renamed_from=["amt"])}
            ),
        )["contracts"]

        assert contracts.get("breaking_changes", []) == []
        assert [r["renamed_to"] for r in contracts["renamed_fields"]] == ["total"]
