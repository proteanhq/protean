"""The generated schemas of a required field accept ``None`` when the field does."""

from __future__ import annotations

import io
import json
from typing import Any

import jsonschema
import pytest

from protean import Aggregate, Event, ValueObject
from protean.ir.diff import classify_changes, diff_ir
from protean.ir.generators.avro import (
    generate_avro_schema,
    generate_avro_schemas,
    has_emittable_default,
)
from protean.ir.generators.protobuf import generate_proto_schema
from protean.ir.generators.schema import generate_element_schema, generate_schemas
from protean.ir.generators.schema_writer import write_schemas
from protean.utils import fqn

NULL = {"type": "null"}

STRING = {"kind": "standard", "type": "String"}
STRING_LIST = {"kind": "standard", "type": "List", "content_type": "String"}
STRING_SET = {"kind": "standard", "type": "Set", "content_type": "String"}
STRING_DICT = {"kind": "standard", "type": "Dict", "content_type": "String"}
INTEGER = {"kind": "standard", "type": "Integer"}
ADDRESS = {"kind": "value_object", "target": "app.Address"}
ADDRESS_LIST = {"kind": "value_object_list", "target": "app.Address"}
ADDRESS_DICT = {"kind": "value_object_dict", "target": "app.Address"}

ELEMENTS = {
    "app.Address": {
        "element_type": "VALUE_OBJECT",
        "name": "Address",
        "fqn": "app.Address",
        "fields": {"city": {**STRING, "required": True}},
    }
}
ADDRESS_RECORD = {
    "type": "record",
    "name": "Address",
    "namespace": "app",
    "fields": [{"name": "city", "type": "string"}],
}
STRING_ARRAY = {"type": "array", "items": "string"}

SHAPES = pytest.mark.parametrize(
    ("field", "json_type", "avro_type", "proto_line"),
    [
        pytest.param(
            STRING, {"type": "string"}, "string", "optional string f = 1;", id="string"
        ),
        pytest.param(
            STRING_LIST,
            {"type": "array", "items": {"type": "string"}},
            STRING_ARRAY,
            "repeated string f = 1;",
            id="list",
        ),
        pytest.param(
            STRING_SET,
            {"type": "array", "items": {"type": "string"}, "uniqueItems": True},
            STRING_ARRAY,
            "repeated string f = 1;",
            id="set",
        ),
        pytest.param(
            STRING_DICT,
            {"type": "object", "additionalProperties": {"type": "string"}},
            {"type": "map", "values": "string"},
            "map<string, string> f = 1;",
            id="dict",
        ),
        pytest.param(
            ADDRESS,
            {"$ref": "#/$defs/app.Address"},
            ADDRESS_RECORD,
            "optional Address f = 1;",
            id="value_object",
        ),
        pytest.param(
            INTEGER, {"type": "integer"}, "long", "optional int64 f = 1;", id="integer"
        ),
        pytest.param(
            ADDRESS_LIST,
            {"type": "array", "items": {"$ref": "#/$defs/app.Address"}},
            {"type": "array", "items": ADDRESS_RECORD},
            "repeated Address f = 1;",
            id="value_object_list",
        ),
        pytest.param(
            ADDRESS_DICT,
            {
                "type": "object",
                "additionalProperties": {"$ref": "#/$defs/app.Address"},
            },
            {"type": "map", "values": ADDRESS_RECORD},
            "map<string, Address> f = 1;",
            id="value_object_dict",
        ),
    ],
)


def _event(**fields: dict[str, Any]) -> dict[str, Any]:
    return {"element_type": "EVENT", "name": "E", "fqn": "app.E", "fields": fields}


def _json_schema(field: dict[str, Any]) -> dict[str, Any]:
    return generate_element_schema(_event(f=field), all_elements=ELEMENTS)


def _avro_field(field: dict[str, Any]) -> dict[str, Any]:
    (entry,) = generate_avro_schema(_event(f=field), all_elements=ELEMENTS)["fields"]
    return entry


def _proto_line(field: dict[str, Any]) -> str:
    text = generate_proto_schema(
        _event(f=field), all_elements=ELEMENTS, import_path=lambda _: None
    )
    (line,) = [line.strip() for line in text.splitlines() if " f = " in line]
    return line


class TestRequiredFieldThatAcceptsNone:
    @SHAPES
    def test_json_schema(self, field, json_type, avro_type, proto_line):
        schema = _json_schema({**field, "required": True, "nullable": True})

        assert schema["required"] == ["f"]
        assert schema["properties"]["f"] == {"anyOf": [json_type, NULL]}

    @SHAPES
    def test_avro(self, field, json_type, avro_type, proto_line):
        entry = _avro_field({**field, "required": True, "nullable": True})

        assert entry == {"name": "f", "type": ["null", avro_type]}

    @SHAPES
    def test_protobuf(self, field, json_type, avro_type, proto_line):
        assert _proto_line({**field, "required": True, "nullable": True}) == proto_line

    def test_avro_drops_a_static_default(self):
        field = {**STRING, "required": True, "nullable": True, "default": "a"}

        assert _avro_field(field) == {"name": "f", "type": ["null", "string"]}
        assert has_emittable_default(field) is False

    def test_a_protobuf_value_object_with_no_target_is_an_unlabelled_map(self):
        field = {"kind": "value_object", "required": True, "nullable": True}

        assert _proto_line(field) == "map<string, string> f = 1;"


class TestFieldsWithNoNullableKey:
    @pytest.mark.parametrize("presence", ["required", "identifier"])
    def test_a_required_field_refuses_null(self, presence):
        field = {**STRING, presence: True}
        schema = _json_schema(field)

        assert schema["required"] == ["f"]
        assert schema["properties"]["f"] == {"type": "string"}
        assert _avro_field(field) == {"name": "f", "type": "string"}
        assert _proto_line(field) == "string f = 1;"

    def test_a_required_field_keeps_its_avro_default(self):
        field = {**STRING, "required": True, "default": "a"}

        assert _avro_field(field) == {"name": "f", "type": "string", "default": "a"}
        assert has_emittable_default(field) is True

    @pytest.mark.parametrize("default", [{}, {"default": "a"}])
    def test_a_field_that_is_not_required_refuses_null(self, default):
        field = {**STRING, **default}
        schema = _json_schema(field)

        assert "required" not in schema
        assert schema["properties"]["f"] == {"type": "string", **default}
        assert _avro_field(field) == {"name": "f", "type": "string", **default}
        assert _proto_line(field) == "string f = 1;"
        assert has_emittable_default(field) is bool(default)


class Address(ValueObject):
    city: str
    landmark: str | None


class Thing(Aggregate):
    maybe: str | None


class Happened(Event, part_of=Thing):
    maybe: str | None
    addr: Address | None
    tags: list[str] | None


@pytest.fixture
def ir(test_domain) -> dict[str, Any]:
    test_domain.register(Address)
    test_domain.register(Thing)
    test_domain.register(Happened, part_of=Thing)
    test_domain.init(traverse=False)
    return test_domain.to_ir()


def _payload(**values: Any) -> dict[str, Any]:
    payload = Happened(**values).to_dict()
    payload.pop("_metadata", None)
    return payload


PAYLOADS = pytest.mark.parametrize(
    "values",
    [
        {"maybe": None, "addr": None, "tags": None},
        {
            "maybe": "a",
            "addr": {"city": "Pune", "landmark": None},
            "tags": ["b"],
        },
    ],
    ids=["none", "nested-none"],
)


class TestPayloadsOfABuiltEvent:
    @staticmethod
    def _event_payload(values: dict[str, Any]) -> dict[str, Any]:
        addr = values["addr"]
        return _payload(**{**values, "addr": Address(**addr) if addr else None})

    @PAYLOADS
    def test_the_payload_passes_its_json_schema(self, ir, values):
        payload = self._event_payload(values)

        assert payload == values
        jsonschema.validate(payload, generate_schemas(ir)[fqn(Happened)])

    def test_the_json_schema_refuses_a_payload_without_the_field(self, ir):
        payload = _payload(maybe=None, addr=None, tags=None)
        del payload["maybe"]

        with pytest.raises(
            jsonschema.ValidationError, match="'maybe' is a required property"
        ):
            jsonschema.validate(payload, generate_schemas(ir)[fqn(Happened)])

    @PAYLOADS
    def test_the_payload_round_trips_through_avro(self, ir, values):
        fastavro = pytest.importorskip("fastavro")
        schema = fastavro.parse_schema(generate_avro_schemas(ir)[fqn(Happened)])
        buffer = io.BytesIO()
        fastavro.schemaless_writer(buffer, schema, self._event_payload(values))
        buffer.seek(0)

        assert fastavro.schemaless_reader(buffer, schema, None) == values


class TestNestedValueObject:
    def test_its_field_accepts_null_in_the_json_schema_defs(self, ir):
        address = generate_schemas(ir)[fqn(Happened)]["$defs"][fqn(Address)]

        assert address["required"] == ["city", "landmark"]
        assert NULL in address["properties"]["landmark"]["anyOf"]
        assert "anyOf" not in address["properties"]["city"]

    def test_its_field_accepts_null_in_the_nested_avro_record(self, ir):
        fields = {
            f["name"]: f for f in generate_avro_schemas(ir)[fqn(Happened)]["fields"]
        }
        null, record = fields["addr"]["type"]

        assert null == "null"
        assert record["fields"] == [
            {"name": "city", "type": "string"},
            {"name": "landmark", "type": ["null", "string"]},
        ]

    def test_its_field_is_optional_in_the_nested_protobuf_message(self, ir):
        events = ir["clusters"][fqn(Thing)]["events"]
        address = {**ELEMENTS["app.Address"], "fqn": fqn(Address)}
        address["fields"] = {
            "city": {**STRING, "required": True},
            "landmark": {**STRING, "required": True, "nullable": True},
        }

        text = generate_proto_schema(
            events[fqn(Happened)],
            all_elements={fqn(Address): address},
            import_path=lambda _: None,
        )

        assert "    string city = 1;" in text
        assert "    optional string landmark = 2;" in text


class TestWrittenFiles:
    def test_the_json_file_wraps_a_reference_to_another_file(self, ir, tmp_path):
        write_schemas(ir, tmp_path, fmt="json")
        (path,) = tmp_path.rglob("Happened.v1.json")
        schema = json.loads(path.read_text(encoding="utf-8"))

        assert schema["required"] == ["addr", "maybe", "tags"]
        ref, null = schema["properties"]["addr"]["anyOf"]
        assert null == NULL
        assert (path.parent / ref["$ref"]).resolve().is_file()

    def test_the_avro_file_names_the_other_record_in_the_union(self, ir, tmp_path):
        write_schemas(ir, tmp_path, fmt="avro")
        (path,) = tmp_path.rglob("Happened.v1.avsc")
        fields = json.loads(path.read_text(encoding="utf-8"))["fields"]

        assert fields[0] == {"name": "addr", "type": ["null", fqn(Address)]}

    def test_the_protobuf_file_labels_each_field(self, ir, tmp_path):
        write_schemas(ir, tmp_path, fmt="protobuf")
        (path,) = tmp_path.rglob("Happened.v1.proto")
        lines = [line.strip() for line in path.read_text("utf-8").splitlines()]

        assert f"optional .{fqn(Address)} addr = 1;" in lines
        assert "optional string maybe = 2;" in lines
        assert "repeated string tags = 3;" in lines


TIME = {"kind": "standard", "type": "Time"}


def _report(old: dict[str, Any], new: dict[str, Any], *, older: str = "0.3.0"):
    """Classify a change of an event's fields from an IR of version *older* to 0.5.0."""

    def ir_with(fields: dict[str, Any], version: str) -> dict[str, Any]:
        aggregate = {
            "element_type": "AGGREGATE",
            "name": "Order",
            "fqn": "app.Order",
            "fields": {},
        }
        return {
            "ir_version": version,
            "clusters": {
                "app.Order": {
                    "aggregate": aggregate,
                    "entities": {},
                    "value_objects": {},
                    "commands": {},
                    "events": {"app.E": _event(**fields)},
                }
            },
        }

    left, right = ir_with(old, older), ir_with(new, "0.5.0")
    return classify_changes(diff_ir(left, right), left, right)


def _written_by_0_18(field: dict[str, Any]) -> dict[str, Any]:
    """Return *field* in the form that generates the Avro schema 0.18 wrote for it.

    That schema gave every optional field a ``null`` branch and the default ``null``.
    """
    if field.get("required") or field.get("identifier"):
        return field
    return {**field, "nullable": True, "default": None}


def _fastavro_verdict(
    old: dict[str, Any], new: dict[str, Any], values: tuple[list[Any], list[Any]]
) -> str:
    """Return the verdict that fastavro gives when each schema reads the other's records.

    *values* holds the values of the one field that the old and the new schema write.
    """
    fastavro = pytest.importorskip("fastavro")
    from fastavro.read import SchemaResolutionError

    def reads(writer_fields, reader_fields, written) -> bool:
        writer, reader = (
            fastavro.parse_schema(generate_avro_schema(_event(**fields)))
            for fields in (writer_fields, reader_fields)
        )
        (name,) = writer_fields
        for value in written:
            buffer = io.BytesIO()
            fastavro.schemaless_writer(buffer, writer, {name: value})
            buffer.seek(0)
            try:
                fastavro.schemaless_reader(buffer, writer, reader)
            except SchemaResolutionError:
                return False
        return True

    old_values, new_values = values
    return {
        (True, True): "FULL",
        (True, False): "BACKWARD",
        (False, True): "FORWARD",
        (False, False): "NONE",
    }[reads(old, new, old_values), reads(new, old, new_values)]


def _values(accepts_none: bool) -> list[Any]:
    return ["10:00", None] if accepts_none else ["10:00"]


@pytest.mark.no_test_domain
class TestAvroVerdictAgainstAnOlderIR:
    """The older IR is one that 0.18 wrote.

    Avro stores a ``String`` and a ``Time`` as ``string``, so the null branches
    and the defaults alone decide each verdict.
    """

    @pytest.mark.parametrize(
        ("older", "newer", "renamed", "verdict"),
        [
            (
                {"required": True},
                {"required": True, "nullable": True},
                False,
                "BACKWARD",
            ),
            ({"required": True}, {"required": True}, False, "FULL"),
            ({}, {"required": True, "nullable": True}, False, "FULL"),
            ({}, {"required": True}, False, "FORWARD"),
            (
                {"required": True},
                {"required": True, "nullable": True},
                True,
                "BACKWARD",
            ),
            ({}, {"required": True, "nullable": True}, True, "FULL"),
            ({}, {"required": True}, True, "FORWARD"),
        ],
    )
    def test_the_verdict_of_a_type_change_matches_fastavro(
        self, older, newer, renamed, verdict
    ):
        name, alias = ("g", {"renamed_from": ["f"]}) if renamed else ("f", {})
        old = {"f": {**STRING, **older}}
        new = {name: {**TIME, **newer, **alias}}

        report = _report(old, new)

        assert [c.change_type for c in report.breaking_changes] == [
            "field_type_changed"
        ]
        assert report.avro_verdict == verdict
        values = _values(not older), _values("nullable" in newer)
        written = {"f": _written_by_0_18(old["f"])}
        assert _fastavro_verdict(written, new, values) == verdict

    @pytest.mark.parametrize("presence", ["identifier", "required"])
    def test_a_defaulted_field_that_starts_to_accept_none(self, presence):
        old = {"f": {**STRING, presence: True, "default": "a"}}
        new = {"f": {**STRING, "required": True, "nullable": True}}

        report = _report(old, new)

        (change,) = report.avro_type_changes
        assert (
            """Avro type changed from 'string' to '["null", "string"]'"""
            in change.message
        )
        assert report.avro_verdict == "BACKWARD"
        assert _fastavro_verdict(old, new, (_values(False), _values(True))) == (
            "BACKWARD"
        )

    def test_a_defaulted_decimal_that_starts_to_accept_none(self):
        decimal = {"kind": "standard", "type": "Decimal", "precision": 5, "scale": 2}
        old = {"f": {**decimal, "identifier": True, "default": "1.00"}}
        new = {"f": {**decimal, "required": True, "nullable": True}}

        assert _report(old, new).avro_verdict == "BACKWARD"

    def test_a_defaulted_field_that_stops_accepting_none(self):
        old = {"f": {**STRING, "default": "a"}}
        new = {"f": {**STRING, "required": True}}

        report = _report(old, new)

        (change,) = report.avro_type_changes
        assert """from '["null", "string"]' to 'string'""" in change.message
        assert report.avro_verdict == "FORWARD"
        written = {"f": _written_by_0_18(old["f"])}
        values = _values(True), _values(False)
        assert _fastavro_verdict(written, new, values) == "FORWARD"

    def test_a_renamed_defaulted_field_that_starts_to_accept_none(self):
        old = {"f": {**STRING, "identifier": True, "default": "a"}}
        new = {
            "g": {**STRING, "required": True, "nullable": True, "renamed_from": ["f"]}
        }

        assert _report(old, new).avro_verdict == "FULL"
        assert _fastavro_verdict(old, new, (_values(False), _values(True))) == "FULL"

    def test_a_reported_nullability_change_is_not_listed_again_for_avro(self):
        report = _report(
            {"f": {**STRING, "required": True}},
            {"f": {**STRING, "required": True, "nullable": True}},
        )

        assert [c.change_type for c in report.safe_changes] == ["field_made_nullable"]
        assert report.avro_type_changes == []
        assert report.avro_verdict == "BACKWARD"


@pytest.mark.no_test_domain
@pytest.mark.parametrize(
    ("old_presence", "verdict"),
    [
        ({"nullable": True}, "FORWARD"),
        ({"required": True, "nullable": True}, "NONE"),
        ({"required": True, "nullable": True, "default": "a"}, "NONE"),
    ],
)
def test_a_renamed_field_that_stops_accepting_none(old_presence, verdict):
    old = {"f": {**STRING, **old_presence}}
    new = {"g": {**STRING, "required": True, "renamed_from": ["f"]}}

    report = _report(old, new, older="0.5.0")

    assert [c.change_type for c in report.breaking_changes] == [
        "field_made_non_nullable"
    ]
    assert report.avro_verdict == verdict
    assert _fastavro_verdict(old, new, (_values(True), _values(False))) == verdict


@pytest.mark.no_test_domain
@pytest.mark.parametrize(
    ("default", "verdict"),
    [({"default": []}, "FORWARD"), ({"default": ["a"]}, "NONE"), ({}, "NONE")],
)
def test_a_renamed_list_whose_items_stop_accepting_none(default, verdict):
    """The old Avro schema has no default ``["a"]``, because each item is null-first."""
    items = {**STRING_LIST, "required": True}
    old = {"f": {**items, "content_nullable": True, **default}}
    new = {"g": {**items, "renamed_from": ["f"]}}

    report = _report(old, new, older="0.5.0")

    assert [c.change_type for c in report.breaking_changes] == [
        "field_made_non_nullable"
    ]
    assert report.avro_verdict == verdict


@pytest.mark.no_test_domain
@pytest.mark.parametrize("renamed", [False, True])
@pytest.mark.parametrize("field_loses_none", [True, False])
@pytest.mark.parametrize(
    ("collection", "holds"),
    [
        (STRING_LIST, lambda item: [item]),
        (STRING_SET, lambda item: [item]),
        (STRING_DICT, lambda item: {"a": item}),
    ],
    ids=["list", "set", "dict"],
)
def test_none_that_moves_between_a_field_and_its_items(
    collection, holds, field_loses_none, renamed
):
    """Each schema fails on a ``None`` that the other writes under the same name.

    After a rename, an old reader ignores the new name and fills the old one.
    """
    field_accepts = {**collection, "nullable": True}, [holds("x"), None]
    items_accept = {**collection, "content_nullable": True}, [holds("x"), holds(None)]
    sides = [field_accepts, items_accept]
    (old, old_values), (new, new_values) = sides if field_loses_none else sides[::-1]
    # A static default lets an old reader fill the absent name after a rename.
    old_fields = {"f": {**old, "default": {} if collection is STRING_DICT else []}}
    new_fields = {"g": {**new, "renamed_from": ["f"]}} if renamed else {"f": new}

    report = _report(old_fields, new_fields, older="0.5.0")

    assert [c.change_type for c in report.breaking_changes] == [
        "field_made_non_nullable"
    ]
    verdict = "FORWARD" if renamed else "NONE"
    assert report.avro_verdict == verdict
    values = old_values, new_values
    assert _fastavro_verdict(old_fields, new_fields, values) == verdict


@pytest.mark.no_test_domain
def test_an_old_reader_cannot_fill_a_removed_field_that_accepts_none():
    kept = {"kept": {**STRING, "required": True}}
    removed = {"f": {**STRING, "required": True, "nullable": True}}

    report = _report({**kept, **removed}, kept, older="0.5.0")

    assert [c.change_type for c in report.breaking_changes] == ["field_removed"]
    assert report.avro_verdict == "BACKWARD"
