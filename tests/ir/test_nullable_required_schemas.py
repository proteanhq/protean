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
ADDRESS = {"kind": "value_object", "target": "app.Address"}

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
            {"type": "object"},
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
    def test_an_optional_field_accepts_null(self, default):
        field = {**STRING, **default}
        schema = _json_schema(field)

        assert "required" not in schema
        assert schema["properties"]["f"] == {
            "anyOf": [{"type": "string"}, NULL],
            **default,
        }
        assert _avro_field(field) == {
            "name": "f",
            "type": ["null", "string"],
            "default": None,
        }
        assert _proto_line(field) == "optional string f = 1;"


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


@pytest.mark.no_test_domain
class TestAvroVerdictAgainstAnOlderIR:
    """The older IR is one that 0.18 wrote, and the field's type changes to ``Time``.

    Avro stores a ``String`` and a ``Time`` as ``string``, so the null branches
    alone decide the verdict.
    """

    @staticmethod
    def _report(old: dict[str, Any], new: dict[str, Any]):
        def ir_with(field: dict[str, Any], version: str) -> dict[str, Any]:
            aggregate = {
                "element_type": "AGGREGATE",
                "name": "Order",
                "fqn": "app.Order",
                "fields": {"f": field},
            }
            return {
                "ir_version": version,
                "clusters": {
                    "app.Order": {
                        "aggregate": aggregate,
                        "entities": {},
                        "value_objects": {},
                        "commands": {},
                        "events": {},
                    }
                },
            }

        left, right = ir_with(old, "0.3.0"), ir_with(new, "0.5.0")
        return classify_changes(diff_ir(left, right), left, right)

    @pytest.mark.parametrize(
        ("older", "newer", "verdict"),
        [
            ({"required": True}, {"required": True, "nullable": True}, "BACKWARD"),
            ({"required": True}, {"required": True}, "FULL"),
            ({}, {"required": True, "nullable": True}, "FULL"),
            ({}, {"required": True}, "FORWARD"),
        ],
    )
    def test_the_verdict_follows_the_null_branches(self, older, newer, verdict):
        report = self._report(
            {**STRING, **older}, {"kind": "standard", "type": "Time", **newer}
        )

        assert [c.change_type for c in report.breaking_changes] == [
            "field_type_changed"
        ]
        assert report.avro_verdict == verdict

    def test_the_backward_verdict_matches_fastavro(self):
        fastavro = pytest.importorskip("fastavro")
        from fastavro.read import SchemaResolutionError

        old = fastavro.parse_schema(
            generate_avro_schema(_event(f={**STRING, "required": True}))
        )
        new = fastavro.parse_schema(
            generate_avro_schema(
                _event(
                    f={
                        "kind": "standard",
                        "type": "Time",
                        "required": True,
                        "nullable": True,
                    }
                )
            )
        )

        def transfer(writer, reader, record):
            buffer = io.BytesIO()
            fastavro.schemaless_writer(buffer, writer, record)
            buffer.seek(0)
            return fastavro.schemaless_reader(buffer, writer, reader)

        assert transfer(old, new, {"f": "10:00"}) == {"f": "10:00"}
        with pytest.raises(SchemaResolutionError):
            transfer(new, old, {"f": None})
