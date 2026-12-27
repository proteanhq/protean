"""IR emission for a ``Custom`` field.

The builder writes a ``Custom`` field as kind ``standard``, with the IR type of
the Python type it wraps. The IR schema discriminates fields on ``kind``, so an
IR document with a custom field has to validate against the schema.
"""

import copy
import functools
import json
from decimal import Decimal
from typing import Annotated, Any

import pytest
from jsonschema import ValidationError, validate
from pydantic import PlainSerializer, PlainValidator, field_validator

from protean import Aggregate
from protean._deprecation import RemovedInProtean021Warning
from protean.domain import Domain
from protean.fields import Custom, String
from protean.fields.spec import field
from protean.ir import load_schema
from protean.ir.builder import IRBuilder
from protean.ir.generators.avro import generate_avro_schemas
from protean.ir.generators.schema import generate_schemas
from tests.field.coupons import (
    CouponCode,
    CouponDumper,
    dump_coupon,
    dump_coupon_number,
    make_coupon,
)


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
    def test_custom_field_carries_the_standard_kind(self, brand_field):
        assert brand_field["kind"] == "standard"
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
        assert fact_event["fields"]["brand"]["kind"] == "standard"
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
        assert custom_type_fields[name]["kind"] == "standard"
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
            assert badge["kind"] == "standard"
            assert badge["type"] == "String"
        finally:
            domain.close()


def dump_coupon_document(coupon: CouponCode) -> dict[str, Any]:
    return {"code": coupon.code}


def dump_coupon_amount(coupon: CouponCode) -> Decimal:
    return Decimal(coupon.number)


def read_coupon_text(value: Any) -> CouponCode:
    if not isinstance(value, str):
        raise TypeError("a coupon code is text")
    return CouponCode(value)


type NumberedCoupon = Annotated[
    CouponCode | None, field(converter=make_coupon, serializer=dump_coupon_number)
]


class Checkout(Aggregate, fact_events=True):
    text: CouponCode = field(converter=make_coupon, serializer=dump_coupon)
    number: CouponCode | None = field(
        default=None,
        converter=make_coupon,
        serializer=dump_coupon_number,
        max_value=99,
    )
    amount: CouponCode | None = field(
        default=None,
        converter=make_coupon,
        serializer=dump_coupon_amount,
        min_value=Decimal("0.01"),
    )
    document: CouponCode | None = field(
        default=None, converter=make_coupon, serializer=dump_coupon_document
    )
    unnamed: CouponCode = field(
        default="SAVE10",
        converter=functools.partial(make_coupon, prefix=""),
        serializer=CouponDumper(),
    )
    built: CouponCode = field(
        default=CouponCode("SAVE20"),
        converter=CouponCode,
        serializer=dump_coupon_number,
    )
    raw: CouponCode = field(
        default="SAVE10", converter=make_coupon, serializer=dump_coupon_number
    )
    several: list[NumberedCoupon] = field(default=("SAVE10", CouponCode("SAVE20")))
    by_name: dict[str, NumberedCoupon] = field(default_factory=dict)


with pytest.warns(RemovedInProtean021Warning):

    class PreparedCheckout(Aggregate):
        coupon: CouponCode = field(
            default=10, converter=read_coupon_text, serializer=dump_coupon_number
        )

        @field_validator("coupon", mode="before")
        @classmethod
        def add_prefix(cls, value: Any) -> Any:
            return f"SAVE{value}" if isinstance(value, int) else value


@pytest.fixture(scope="module")
def checkout_ir():
    domain = Domain(name="Converted Field IR")
    try:
        domain.register(Checkout)

        domain.init(traverse=False)
        return IRBuilder(domain).build()
    finally:
        domain.close()


@pytest.fixture(scope="module")
def checkout_fields(checkout_ir):
    (cluster,) = checkout_ir["clusters"].values()
    return cluster["aggregate"]["fields"]


@pytest.mark.no_test_domain
class TestConvertedFieldIR:
    """A field declared with ``field(converter=..., serializer=...)``."""

    def test_the_type_comes_from_the_serializer(self, checkout_fields):
        assert checkout_fields["text"] == {
            "kind": "standard",
            "type": "String",
            "required": True,
            "converter": "make_coupon",
            "serializer": "dump_coupon",
        }
        assert checkout_fields["number"] == {
            "kind": "standard",
            "type": "Integer",
            "nullable": True,
            "max_value": 99,
            "converter": "make_coupon",
            "serializer": "dump_coupon_number",
        }
        assert checkout_fields["document"]["type"] == "Dict"

    def test_a_decimal_bound_is_written_as_text(self, checkout_fields):
        assert checkout_fields["amount"]["type"] == "Decimal"
        assert checkout_fields["amount"]["min_value"] == "0.01"

    def test_a_partial_and_a_callable_object_have_a_name(self, checkout_fields):
        assert checkout_fields["unnamed"]["converter"] == "make_coupon"
        assert checkout_fields["unnamed"]["serializer"] == "CouponDumper"

    def test_a_class_gives_its_own_name(self, checkout_fields):
        assert checkout_fields["built"]["converter"] == "CouponCode"

    def test_the_default_is_the_serialized_value(self, checkout_fields):
        assert checkout_fields["unnamed"]["default"] == "SAVE10"
        assert checkout_fields["built"]["default"] == 20

    def test_a_raw_default_is_converted_and_serialized(self, checkout_ir):
        (cluster,) = checkout_ir["clusters"].values()
        elements = [cluster["aggregate"], *cluster["events"].values()]
        assert len(elements) == 2
        for element in elements:
            assert element["fields"]["raw"]["type"] == "Integer"
            assert element["fields"]["raw"]["default"] == 10
            assert element["fields"]["several"]["default"] == [10, 20]
            assert element["fields"]["number"].get("default") is None

    def test_a_default_the_converter_refuses_stays_as_declared(self):
        domain = Domain(name="Prepared Field IR")
        try:
            domain.register(PreparedCheckout)
            domain.init(traverse=False)
            with domain.domain_context():
                instance = PreparedCheckout()
            (cluster,) = IRBuilder(domain).build()["clusters"].values()
        finally:
            domain.close()
        assert instance.coupon == CouponCode("SAVE10")
        assert cluster["aggregate"]["fields"]["coupon"]["default"] == 10

    def test_a_dict_value_records_the_stored_type(self, checkout_fields):
        assert checkout_fields["by_name"]["content_type"] == "Integer"
        assert checkout_fields["by_name"]["content_nullable"] is True

    def test_a_field_with_neither_option_has_neither_key(self, checkout_fields):
        assert checkout_fields["id"]["kind"] in ("auto", "identifier")
        assert not {"converter", "serializer"} & checkout_fields["id"].keys()

    def test_the_document_validates_against_the_schema(self, checkout_ir):
        json.dumps(checkout_ir)
        validate(instance=checkout_ir, schema=load_schema())

    @pytest.mark.parametrize("key", ["converter", "serializer"])
    @pytest.mark.parametrize("value", [5, None, "", ["make_coupon"]])
    def test_the_schema_refuses_a_name_that_is_no_text(self, checkout_ir, key, value):
        document = copy.deepcopy(checkout_ir)
        (cluster,) = document["clusters"].values()
        cluster["aggregate"]["fields"]["text"][key] = value
        with pytest.raises(ValidationError) as exc:
            validate(instance=document, schema=load_schema())
        # The entry matches no field kind. ``context`` holds the error of each.
        assert any(
            error.instance == value for error in exc.value.context or [exc.value]
        )

    def test_the_generators_describe_the_stored_type(self, checkout_ir):
        (schema,) = [
            schema
            for name, schema in generate_schemas(checkout_ir).items()
            if name.endswith(".Checkout")
        ]
        assert schema["properties"]["text"] == {"type": "string"}
        assert schema["properties"]["number"]["anyOf"] == [
            {"type": "integer", "maximum": 99},
            {"type": "null"},
        ]
        (record,) = [
            record
            for name, record in generate_avro_schemas(checkout_ir).items()
            if name.endswith(".Checkout")
        ]
        types = {entry["name"]: entry["type"] for entry in record["fields"]}
        assert types["text"] == "string"
        assert types["number"] == ["null", "long"]
