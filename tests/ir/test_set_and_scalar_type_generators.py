"""Generator output for sets, value-object collections and the newer scalar types."""

import datetime
import json
import re
import uuid

import jsonschema
import pytest

from protean import Aggregate, Event, ValueObject
from protean.domain import Domain
from protean.fields import field
from protean.ir.generators.avro import generate_avro_schemas
from protean.ir.generators.clusters import generate_cluster_diagram
from protean.ir.generators.schema import generate_schemas
from protean.ir.generators.schema_writer import write_schemas
from protean.utils import fqn


class Wheel(ValueObject):
    name: str


class Kit(Aggregate):
    u: uuid.UUID
    t: datetime.time
    d: datetime.timedelta
    b: bytes
    labels: set[str] = field(max_length=2)
    wheels: set[Wheel]
    spares: list[Wheel]
    catalog: dict[str, Wheel]


class Packed(Event, part_of=Kit):
    tags: set[str]
    book: dict[str, Wheel]
    u: uuid.UUID
    t: datetime.time
    d: datetime.timedelta
    b: bytes


class Booking(Aggregate):
    day: datetime.date
    maybe: datetime.date | None
    days: list[datetime.date]
    by_key: dict[str, datetime.date]


class Booked(Event, part_of=Booking):
    day: datetime.date
    maybe: datetime.date | None
    days: list[datetime.date]
    by_key: dict[str, datetime.date]


class Shift(Aggregate):
    starts: datetime.datetime
    breaks: list[datetime.datetime]
    checks: dict[str, datetime.datetime]


@pytest.fixture(scope="module")
def domain():
    domain = Domain(name="Set Generators")
    try:
        for cls in (Wheel, Kit, Packed):
            domain.register(cls)
        domain.init(traverse=False)
        yield domain
    finally:
        domain.close()


@pytest.fixture(scope="module")
def ir(domain):
    return domain.to_ir()


@pytest.fixture(scope="module")
def json_schemas(ir):
    return generate_schemas(ir)


@pytest.fixture(scope="module")
def avro_fields(ir):
    schemas = generate_avro_schemas(ir)
    return {
        name: {f["name"]: f["type"] for f in schemas[fqn(cls)]["fields"]}
        for name, cls in (("kit", Kit), ("packed", Packed))
    }


@pytest.fixture(scope="module")
def protos(ir, tmp_path_factory):
    output_dir = tmp_path_factory.mktemp("proto")
    write_schemas(ir, output_dir, fmt="protobuf")
    kit_dir = output_dir / "schemas" / "Kit"
    return {
        "kit": (kit_dir / "aggregates" / "Kit.v1.proto").read_text(),
        "packed": (kit_dir / "events" / "Packed.v1.proto").read_text(),
    }


@pytest.mark.no_test_domain
class TestJsonSchema:
    def test_a_bounded_set_is_a_unique_array_with_max_items(self, json_schemas):
        labels = json_schemas[fqn(Kit)]["properties"]["labels"]
        assert labels["type"] == "array"
        assert labels["items"] == {"type": "string"}
        assert labels["uniqueItems"] is True
        assert labels["maxItems"] == 2

    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("u", {"type": "string", "format": "uuid"}),
            ("t", {"type": "string"}),
            ("d", {"type": "string"}),
            ("b", {"type": "string", "contentEncoding": "base64"}),
        ],
    )
    def test_scalar_type(self, json_schemas, name, expected):
        assert json_schemas[fqn(Kit)]["properties"][name] == expected

    def test_a_value_object_set_is_a_unique_array_of_the_def(self, json_schemas):
        wheels = json_schemas[fqn(Kit)]["properties"]["wheels"]
        assert wheels["uniqueItems"] is True
        assert wheels["items"] == {"$ref": f"#/$defs/{fqn(Wheel)}"}

    def test_an_event_set_and_value_object_dict(self, json_schemas):
        properties = json_schemas[fqn(Packed)]["properties"]
        assert properties["tags"]["uniqueItems"] is True
        assert properties["tags"]["items"] == {"type": "string"}
        assert properties["book"]["type"] == "object"
        assert properties["book"]["additionalProperties"] == {
            "$ref": f"#/$defs/{fqn(Wheel)}"
        }

    def test_an_event_to_dict_validates_with_format_assertion(
        self, domain, json_schemas
    ):
        schema = json_schemas[fqn(Packed)]
        validator = jsonschema.Draft202012Validator(
            schema, format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER
        )
        with domain.domain_context():
            packed = Packed(
                tags={"x", "y"},
                book={"front": Wheel(name="front")},
                u=uuid.uuid4(),
                t=datetime.time(9, 30),
                d=datetime.timedelta(seconds=5),
                b=b"ab",
            )
            payload = packed.to_dict()
        payload.pop("_metadata", None)

        validator.validate(payload)
        assert payload["b"] == "YWI="

    def test_format_assertion_rejects_a_bad_uuid(self, json_schemas):
        validator = jsonschema.Draft202012Validator(
            json_schemas[fqn(Kit)]["properties"]["u"],
            format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER,
        )
        with pytest.raises(jsonschema.ValidationError):
            validator.validate("not-a-uuid")


@pytest.mark.no_test_domain
class TestAvro:
    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("u", {"type": "string", "logicalType": "uuid"}),
            ("t", "string"),
            ("d", "string"),
            ("b", "string"),
            ("labels", {"type": "array", "items": "string"}),
        ],
    )
    def test_kit_field(self, avro_fields, name, expected):
        assert avro_fields["kit"][name] == expected

    def test_a_value_object_set_is_an_array_of_the_record(self, avro_fields):
        # Avro defines a record once. The ``catalog`` field sorts first and
        # defines ``Wheel``, so the set names it.
        assert avro_fields["kit"]["catalog"]["values"]["name"] == "Wheel"
        assert avro_fields["kit"]["wheels"] == {"type": "array", "items": fqn(Wheel)}

    def test_an_event_set_and_value_object_dict(self, avro_fields):
        assert avro_fields["packed"]["tags"] == {"type": "array", "items": "string"}
        book = avro_fields["packed"]["book"]
        assert book["type"] == "map"
        assert book["values"]["name"] == "Wheel"


@pytest.mark.no_test_domain
class TestProtobuf:
    @pytest.mark.parametrize(
        "line",
        [
            "string u = ",
            "string t = ",
            "string d = ",
            "bytes b = ",
            "repeated string labels = ",
            f"repeated .{__name__}.Wheel wheels = ",
        ],
    )
    def test_kit_field(self, protos, line):
        assert line in protos["kit"]

    def test_an_event_set_and_value_object_dict(self, protos):
        assert "repeated string tags = " in protos["packed"]
        assert f"map<string, .{__name__}.Wheel> book = " in protos["packed"]

    @pytest.mark.parametrize("element", ["kit", "packed"])
    def test_the_file_imports_the_value_object_file(self, protos, element):
        assert 'import "Kit/value_objects/Wheel.v1.proto";' in protos[element]


@pytest.fixture(scope="module")
def temporal_domain():
    domain = Domain(name="Temporal Generators")
    try:
        for cls in (Booking, Booked, Shift):
            domain.register(cls)
        domain.init(traverse=False)
        yield domain
    finally:
        domain.close()


@pytest.fixture(scope="module")
def temporal_protos(temporal_domain, tmp_path_factory):
    output_dir = tmp_path_factory.mktemp("temporal_proto")
    write_schemas(temporal_domain.to_ir(), output_dir, fmt="protobuf")
    schemas = output_dir / "schemas"
    return {
        Booking: (schemas / "Booking" / "aggregates" / "Booking.v1.proto").read_text(),
        Booked: (schemas / "Booking" / "events" / "Booked.v1.proto").read_text(),
        Shift: (schemas / "Shift" / "aggregates" / "Shift.v1.proto").read_text(),
    }


def _value_type(proto: str, name: str) -> str:
    """Return the type the file gives the field, its items or its map values."""
    match = re.search(
        rf"^  (?:optional |repeated )?(?:map<string, ([\w.]+)>|([\w.]+)) {name} = \d+;$",
        proto,
        flags=re.MULTILINE,
    )
    assert match, f"no field {name!r} in:\n{proto}"
    return match[1] or match[2]


def _parse(proto_type: str, value: str):
    """Parse the JSON form of ``value`` as a message of ``proto_type``."""
    # ``protobuf`` is an optional dependency.
    from google.protobuf import json_format, timestamp_pb2, wrappers_pb2

    message = {
        "string": wrappers_pb2.StringValue,
        ".google.protobuf.Timestamp": timestamp_pb2.Timestamp,
    }[proto_type]()
    return json_format.Parse(json.dumps(value), message)


@pytest.mark.no_test_domain
class TestProtobufDateAndDateTime:
    @pytest.mark.parametrize(
        ("cls", "expected"),
        [
            (
                Booking,
                [
                    "  map<string, string> by_key = 1;",
                    "  string day = 2;",
                    "  repeated string days = 3;",
                    "  optional string maybe = 5;",
                ],
            ),
            (
                Booked,
                [
                    "  map<string, string> by_key = 1;",
                    "  string day = 2;",
                    "  repeated string days = 3;",
                    "  optional string maybe = 4;",
                ],
            ),
        ],
    )
    def test_a_date_is_a_string_in_every_shape(self, temporal_protos, cls, expected):
        """A date, a list item and a dict value are written as ``string`` (#3000)."""
        lines = temporal_protos[cls].splitlines()
        assert [line for line in expected if line not in lines] == []

    @pytest.mark.parametrize("cls", [Booking, Booked])
    def test_a_file_with_no_datetime_does_not_import_timestamp(
        self, temporal_protos, cls
    ):
        assert "google/protobuf/timestamp.proto" not in temporal_protos[cls]

    @pytest.mark.parametrize("cls", [Booking, Booked])
    def test_date_payloads_parse_against_the_written_types(
        self, temporal_domain, temporal_protos, cls
    ):
        """The JSON payload of each date shape parses against its type (#3000)."""
        pytest.importorskip("google.protobuf")
        with temporal_domain.domain_context():
            payload = cls(
                day=datetime.date(2026, 1, 1),
                maybe=datetime.date(2026, 1, 2),
                days=[datetime.date(2026, 1, 3), datetime.date(2026, 1, 4)],
                by_key={"first": datetime.date(2026, 1, 5)},
            ).to_dict()
        proto = temporal_protos[cls]

        def parsed(name, value):
            return _parse(_value_type(proto, name), value).value

        assert parsed("day", payload["day"]) == "2026-01-01"
        assert parsed("maybe", payload["maybe"]) == "2026-01-02"
        assert [parsed("days", item) for item in payload["days"]] == [
            "2026-01-03",
            "2026-01-04",
        ]
        assert {k: parsed("by_key", v) for k, v in payload["by_key"].items()} == {
            "first": "2026-01-05"
        }

    def test_a_datetime_is_a_timestamp_in_every_shape(self, temporal_protos):
        lines = temporal_protos[Shift].splitlines()
        assert 'import "google/protobuf/timestamp.proto";' in lines
        assert "  repeated .google.protobuf.Timestamp breaks = 1;" in lines
        assert "  map<string, .google.protobuf.Timestamp> checks = 2;" in lines
        assert "  .google.protobuf.Timestamp starts = 4;" in lines

    def test_datetime_payloads_parse_against_the_written_types(
        self, temporal_domain, temporal_protos
    ):
        pytest.importorskip("google.protobuf")
        moment = datetime.datetime(2026, 1, 1, 9, 30, tzinfo=datetime.UTC)
        with temporal_domain.domain_context():
            payload = Shift(
                starts=moment, breaks=[moment], checks={"first": moment}
            ).to_dict()
        proto = temporal_protos[Shift]

        def parsed(name, value):
            message = _parse(_value_type(proto, name), value)
            return message.ToDatetime(tzinfo=datetime.UTC)

        assert parsed("starts", payload["starts"]) == moment
        assert [parsed("breaks", item) for item in payload["breaks"]] == [moment]
        assert {k: parsed("checks", v) for k, v in payload["checks"].items()} == {
            "first": moment
        }


@pytest.mark.no_test_domain
class TestClusterDiagram:
    @pytest.mark.parametrize("name", ["wheels", "spares", "catalog"])
    def test_a_value_object_collection_draws_a_composition_edge(self, ir, name):
        diagram = generate_cluster_diagram(ir)
        assert any(
            "*--" in line and line.endswith(f": {name}")
            for line in diagram.splitlines()
        )
