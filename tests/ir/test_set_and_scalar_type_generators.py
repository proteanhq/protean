"""Generator output for sets, value-object collections and the newer scalar types."""

import datetime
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


@pytest.mark.no_test_domain
class TestClusterDiagram:
    @pytest.mark.parametrize("name", ["wheels", "spares", "catalog"])
    def test_a_value_object_collection_draws_a_composition_edge(self, ir, name):
        diagram = generate_cluster_diagram(ir)
        assert any(
            "*--" in line and line.endswith(f": {name}")
            for line in diagram.splitlines()
        )
