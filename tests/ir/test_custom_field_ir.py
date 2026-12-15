"""IR emission for a ``Custom`` field.

A ``Custom`` field carries ``field_kind="custom"``, which the builder copies
straight into the IR as ``"kind": "custom"``. The IR schema discriminates fields
on ``kind``, so without a matching definition the whole IR document fails schema
validation the moment a domain declares one custom field.
"""

import json

import pytest
from jsonschema import ValidationError, validate
from pydantic import PlainSerializer, PlainValidator

from protean import Aggregate
from protean.domain import Domain
from protean.fields import Custom, String
from protean.ir import load_schema
from protean.ir.builder import IRBuilder


class Color:
    """An RGB color stored as a ``#RRGGBB`` hex string."""

    __slots__ = ("hex",)

    def __init__(self, value: str) -> None:
        self.hex = str(value).upper()

    def to_dict(self) -> str:
        return self.hex

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Color) and other.hex == self.hex


def parse_color(value: object) -> Color:
    if isinstance(value, Color):
        return value
    return Color(value)  # type: ignore[arg-type]


class Palette(Aggregate):
    name: String(required=True)
    brand: Custom(
        Color,
        validators=[PlainValidator(parse_color)],
        serializers=[PlainSerializer(lambda color: color.hex, return_type=str)],
        required=True,
    )


class Theme(Aggregate):
    name: String(required=True)
    brand: Custom(
        Color,
        validators=[PlainValidator(parse_color)],
        serializers=[PlainSerializer(lambda color: color.hex, return_type=str)],
        default=Color("#FFFFFF"),
    )


class Backdrop(Aggregate, fact_events=True):
    name: String(required=True)
    brand: Custom(
        Color,
        validators=[PlainValidator(parse_color)],
        serializers=[PlainSerializer(lambda color: color.hex, return_type=str)],
        default=Color("#000000"),
    )


class Reading(Aggregate):
    label: String(required=True)
    count: Custom(int, validators=[PlainValidator(lambda v: int(v))])
    ratio: Custom(float, validators=[PlainValidator(lambda v: float(v))])
    code: Custom(str, validators=[PlainValidator(lambda v: str(v))])
    brand: Custom(Color, validators=[PlainValidator(parse_color)])


@pytest.fixture(scope="module")
def ir():
    domain = Domain(name="Custom Field IR")
    try:
        domain.register(Palette)

        domain.init(traverse=False)
        return IRBuilder(domain).build()
    finally:
        domain.close()


@pytest.fixture(scope="module")
def ir_with_default():
    domain = Domain(name="Custom Field Default IR")
    try:
        domain.register(Theme)

        domain.init(traverse=False)
        return IRBuilder(domain).build()
    finally:
        domain.close()


@pytest.fixture(scope="module")
def brand_field(ir):
    cluster = next(c for fqn, c in ir["clusters"].items() if fqn.endswith(".Palette"))
    return cluster["aggregate"]["fields"]["brand"]


@pytest.mark.no_test_domain
class TestCustomFieldIR:
    def test_custom_field_carries_the_custom_kind(self, brand_field):
        assert brand_field["kind"] == "custom"
        assert brand_field["required"] is True


# The builder serializes a custom default, an instance of the custom type,
# because the IR holds only JSON.
@pytest.mark.no_test_domain
class TestCustomFieldDefaultInIR:
    def test_custom_default_is_serialized(self, ir_with_default):
        cluster = next(
            c
            for fqn, c in ir_with_default["clusters"].items()
            if fqn.endswith(".Theme")
        )
        assert cluster["aggregate"]["fields"]["brand"]["default"] == "#FFFFFF"


@pytest.fixture(scope="module")
def fact_event_ir():
    domain = Domain(name="Custom Field Fact Event IR")
    try:
        domain.register(Backdrop)

        domain.init(traverse=False)
        return IRBuilder(domain).build()
    finally:
        domain.close()


@pytest.mark.no_test_domain
class TestCustomDefaultOnAGeneratedElement:
    """A generated element carries no ``FieldSpec``.

    Fact-event generation and value-object projection rebuild a field from the
    source element's ``FieldInfo``, so the builder reads the default off the
    resolved field instead. A custom default is a live instance of the custom
    type there too, and the checksum is computed over ``json.dumps``.
    """

    def test_fact_event_custom_default_is_serialized(self, fact_event_ir):
        cluster = next(
            c
            for fqn, c in fact_event_ir["clusters"].items()
            if fqn.endswith(".Backdrop")
        )
        fact_event = next(
            event
            for name, event in cluster["events"].items()
            if name.endswith("BackdropFactEvent")
        )
        assert fact_event["fields"]["brand"]["kind"] == "custom"
        assert fact_event["fields"]["brand"]["default"] == "#000000"


@pytest.mark.no_test_domain
class TestIRWithACustomFieldIsAValidDocument:
    @pytest.mark.parametrize(
        "ir_fixture",
        ["ir", "ir_with_default", "fact_event_ir"],
        ids=["custom-field", "custom-default", "fact-event-custom-default"],
    )
    def test_ir_serializes_to_json_and_validates_against_the_schema(
        self, request, ir_fixture
    ):
        document = request.getfixturevalue(ir_fixture)
        # The IR is written out as JSON and hashed into the canonical baselines,
        # so an unserialized default breaks every emitter.
        json.dumps(document)
        try:
            validate(instance=document, schema=load_schema())
        except ValidationError as exc:
            pytest.fail(
                f"IR ({ir_fixture}) failed schema validation:\n"
                f"  Path: {'.'.join(str(p) for p in exc.absolute_path)}\n"
                f"  Message: {exc.message}"
            )


@pytest.fixture(scope="module")
def custom_type_fields():
    domain = Domain(name="Custom Field Type Names")
    try:
        domain.register(Reading)

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()
        cluster = next(
            c for fqn, c in ir["clusters"].items() if fqn.endswith(".Reading")
        )
        return cluster["aggregate"]["fields"]
    finally:
        domain.close()


@pytest.mark.no_test_domain
class TestCustomFieldTypeName:
    """The IR ``type`` names the shape the value is stored in.

    The schema, Avro and Protobuf generators read this name, so a custom field
    over a primitive has to report that primitive: ``Custom(int, ...)`` stores
    an integer and must not be published as a string.
    """

    @pytest.mark.parametrize(
        ("name", "ir_type"),
        [
            ("count", "Integer"),
            ("ratio", "Float"),
            ("code", "String"),
            # An arbitrary class serializes through its own ``to_dict``, whose
            # shape the builder cannot know, so it stays String.
            ("brand", "String"),
        ],
    )
    def test_custom_field_type_follows_the_python_type(
        self, custom_type_fields, name, ir_type
    ):
        assert custom_type_fields[name]["kind"] == "custom"
        assert custom_type_fields[name]["type"] == ir_type


class Badge:
    """A custom type that happens to carry its own ``__metadata__``.

    ``Custom`` accepts any class, and a plain class is free to use the name
    ``__metadata__`` for something of its own. The builder must not read that as
    a ``typing.Annotated`` wrapper.
    """

    __metadata__ = ("issued-by-the-badge-office",)

    def __init__(self, value: str) -> None:
        self.label = str(value)

    def to_dict(self) -> str:
        return self.label

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Badge) and other.label == self.label


class Member(Aggregate):
    name: String(required=True)
    badge: Custom(
        Badge,
        validators=[PlainValidator(lambda v: Badge(v))],
        serializers=[PlainSerializer(lambda b: b.label, return_type=str)],
    )


@pytest.mark.no_test_domain
class TestCustomTypeWithItsOwnMetadata:
    def test_a_custom_type_carrying_metadata_still_emits(self):
        domain = Domain(name="Custom Field Metadata Clash")
        try:
            domain.register(Member)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            cluster = next(
                c for fqn, c in ir["clusters"].items() if fqn.endswith(".Member")
            )
            badge = cluster["aggregate"]["fields"]["badge"]
            assert badge["kind"] == "custom"
            assert badge["type"] == "String"
        finally:
            domain.close()
