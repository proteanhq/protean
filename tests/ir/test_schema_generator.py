from __future__ import annotations

import enum
import json
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from urllib.parse import quote

import jsonschema
import pytest
from pydantic import BaseModel

from protean import Aggregate, Domain, Entity, Event, ValueObject
from protean.fields import HasMany, Reference, field
from protean.fields.simple import Float, Integer
from protean.ir.builder import IRBuilder
from protean.ir.generators.schema import (
    _TYPE_MAP,
    DECIMAL_PATTERN,
    _collect_defs,
    _field_to_schema,
    _item_schema,
    generate_element_schema,
    generate_schemas,
)
from protean.utils import fqn as fqn_of

from .elements import (
    build_cluster_test_domain,
    build_command_event_test_domain,
    build_extended_field_test_domain,
    build_field_test_domain,
    build_integration_domain,
    build_published_event_domain,
    build_status_field_domain,
    build_via_and_min_length_domain,
    local_fqn,
)


def _ref(target: str) -> str:
    return f"#/$defs/{quote(target, safe='~')}"


def _ir_for(builder_fn):
    domain = builder_fn()
    return IRBuilder(domain).build()


def _find_element(ir: dict, name: str) -> dict:
    """Return the data-carrying element with this short name from the IR clusters."""
    for cluster in ir.get("clusters", {}).values():
        agg = cluster.get("aggregate", {})
        if agg.get("name") == name:
            return agg
        for section in ("entities", "value_objects", "commands", "events"):
            for elem in cluster.get(section, {}).values():
                if elem.get("name") == name:
                    return elem
    for proj in ir.get("projections", {}).values():
        if proj.get("name") == name:
            return proj
    raise KeyError(f"Element {name!r} not found in IR")


@pytest.mark.no_test_domain
class TestSchemaEnvelope:
    @pytest.fixture(autouse=True)
    def setup(self):
        ir = _ir_for(build_cluster_test_domain)
        element = _find_element(ir, "Order")
        self.schema = generate_element_schema(element)

    def test_schema_dialect(self):
        assert self.schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"

    def test_type_is_object(self):
        assert self.schema["type"] == "object"

    def test_has_properties(self):
        assert "properties" in self.schema

    def test_has_title(self):
        assert self.schema["title"] == "Order"

    def test_has_description(self):
        assert self.schema["description"] == "An order aggregate with invariants."

    def test_has_required(self):
        assert "required" in self.schema
        assert isinstance(self.schema["required"], list)

    def test_keys_sorted(self):
        keys = list(self.schema.keys())
        assert keys == sorted(keys)

    def test_is_valid_json(self):
        json_str = json.dumps(self.schema, sort_keys=True)
        roundtrip = json.loads(json_str)
        assert roundtrip == self.schema


@pytest.mark.no_test_domain
class TestStandardFieldMappings:
    @pytest.fixture(autouse=True)
    def setup(self):
        ir = _ir_for(build_field_test_domain)
        flat = {}
        for cluster in ir.get("clusters", {}).values():
            agg = cluster.get("aggregate", {})
            if agg.get("fqn"):
                flat[agg["fqn"]] = agg
            for section in ("entities", "value_objects"):
                flat.update(cluster.get(section, {}))

        element = _find_element(ir, "Product")
        self.schema = generate_element_schema(element, all_elements=flat)
        self.props = self.schema["properties"]

    def test_string_field(self):
        p = self.props["name"]
        assert p["type"] == "string"
        assert p["maxLength"] == 200

    def test_text_field(self):
        p = self.props["description"]
        # Text is optional, so its schema is an anyOf.
        assert "anyOf" in p
        inner = p["anyOf"][0]
        assert inner["type"] == "string"

    def test_integer_field(self):
        p = self.props["quantity"]
        assert "anyOf" in p
        inner = p["anyOf"][0]
        assert inner["type"] == "integer"
        assert inner["minimum"] == 0

    def test_float_field(self):
        p = self.props["price"]
        assert "anyOf" in p
        inner = p["anyOf"][0]
        assert inner["type"] == "number"
        assert inner["minimum"] == 0.0

    def test_boolean_field(self):
        # A default alone does not make the field accept ``None``.
        assert self.props["is_active"] == {"default": True, "type": "boolean"}

    def test_date_field(self):
        p = self.props["launch_date"]
        assert "anyOf" in p
        inner = p["anyOf"][0]
        assert inner["format"] == "date"
        assert inner["type"] == "string"

    def test_datetime_field(self):
        p = self.props["created_at"]
        assert "anyOf" in p
        inner = p["anyOf"][0]
        assert inner["format"] == "date-time"
        assert inner["type"] == "string"

    def test_auto_field(self):
        p = self.props["id"]
        assert p["type"] == "string"

    def test_identifier_field(self):
        p = self.props["sku"]
        assert p["type"] == "string"


@pytest.mark.no_test_domain
class TestContainerFields:
    @pytest.fixture(autouse=True)
    def setup(self):
        ir = _ir_for(build_field_test_domain)
        element = _find_element(ir, "Product")
        self.schema = generate_element_schema(element)
        self.props = self.schema["properties"]

    def test_list_field_with_content_type(self):
        assert self.props["tags"] == {"items": {"type": "string"}, "type": "array"}

    def test_dict_field(self):
        assert self.props["metadata_field"] == {"type": "object"}

    @pytest.mark.parametrize("content_type", sorted(_TYPE_MAP))
    def test_a_dict_value_and_a_list_item_get_the_same_schema(self, content_type):
        dict_schema = _field_to_schema({"type": "Dict", "content_type": content_type})
        list_schema = _field_to_schema({"type": "List", "content_type": content_type})

        assert dict_schema == {
            "additionalProperties": _item_schema(content_type),
            "type": "object",
        }
        assert dict_schema["additionalProperties"] == list_schema["items"]


class Priority(enum.IntEnum):
    LOW = 1
    HIGH = 2


class Channel(enum.Enum):
    EMAIL = "email"
    SMS = "sms"


class ParcelSize(ValueObject):
    sides: dict[str, int]


class Shipment(Aggregate):
    name: str


class ShipmentPacked(Event, part_of=Shipment):
    ids: dict[str, uuid.UUID]
    counts: dict[str, int]
    priorities: dict[str, Priority]
    channels: dict[str, Channel]
    labels: dict[str, bytes]
    prices: dict[str, Decimal]
    scans: dict[str, datetime]
    extras: dict[str, Any]
    size: ParcelSize


@pytest.mark.no_test_domain
class TestScalarDictValues:
    @pytest.fixture(scope="class")
    def domain(self):
        domain = Domain(name="Scalar Dicts")
        try:
            for cls in (ParcelSize, Shipment, ShipmentPacked):
                domain.register(cls)
            domain.init(traverse=False)
            yield domain
        finally:
            domain.close()

    @pytest.fixture(scope="class")
    def schema(self, domain):
        return generate_schemas(domain.to_ir())[fqn_of(ShipmentPacked)]

    @pytest.fixture
    def payload(self, domain):
        with domain.domain_context():
            payload = ShipmentPacked(
                ids={"a": uuid.uuid4()},
                counts={"a": 3},
                priorities={"a": Priority.HIGH},
                channels={"a": Channel.SMS},
                labels={"a": b"\x00\xff"},
                prices={"a": Decimal("1E+2"), "b": Decimal("9.50")},
                scans={"a": datetime(2026, 1, 2, 3, 4, tzinfo=UTC)},
                extras={"a": None, "b": [1], "c": "x"},
                size=ParcelSize(sides={"a": 4}),
            ).to_dict()
        payload.pop("_metadata")
        return payload

    @staticmethod
    def _error_paths(schema, payload):
        validator = jsonschema.Draft202012Validator(
            schema, format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER
        )
        return [list(error.path) for error in validator.iter_errors(payload)]

    @pytest.mark.parametrize(
        ("name", "values"),
        [
            ("ids", {"format": "uuid", "type": "string"}),
            ("counts", {"type": "integer"}),
            ("priorities", {"type": "integer"}),
            ("channels", {"type": "string"}),
            ("labels", {"contentEncoding": "base64", "type": "string"}),
            ("prices", {"pattern": DECIMAL_PATTERN, "type": "string"}),
            ("scans", {"format": "date-time", "type": "string"}),
        ],
    )
    def test_the_value_type_is_written(self, schema, name, values):
        assert schema["properties"][name]["additionalProperties"] == values

    def test_a_dict_of_any_has_no_value_schema(self, schema):
        assert schema["properties"]["extras"] == {"minProperties": 1, "type": "object"}

    def test_a_dict_inside_a_value_object_has_a_value_schema(self, schema):
        sides = schema["$defs"][fqn_of(ParcelSize)]["properties"]["sides"]
        assert sides["additionalProperties"] == {"type": "integer"}

    def test_an_event_payload_validates(self, schema, payload):
        assert payload["priorities"] == {"a": 2}
        assert payload["scans"] == {"a": "2026-01-02T03:04:00+00:00"}
        assert self._error_paths(schema, payload) == []

    @pytest.mark.parametrize(
        ("name", "value"), [("ids", "not-a-uuid"), ("counts", "x")]
    )
    def test_a_value_of_another_type_is_rejected(self, schema, payload, name, value):
        payload[name] = {"a": value}
        assert self._error_paths(schema, payload) == [[name, "a"]]


class Grade(enum.Enum):
    FIRST = 1
    OTHER = "other"


type Code = int | str


class Reading(BaseModel):
    codes: dict[str, int | str]
    maybe: dict[str, int | str | None]
    aliased: dict[str, Annotated[Code, "code"]]
    annotated: dict[str, Annotated[int, "count"] | str]
    literals: dict[str, Literal[1, "x"]]
    grades: dict[str, Grade]
    items: list[int | str]
    loose: dict[str, int | dict]


class ReadingTaken(Event, Reading, part_of=Shipment):
    counts: dict[str, int]


INTEGER_OR_STRING = {"anyOf": [{"type": "integer"}, {"type": "string"}]}


@pytest.mark.no_test_domain
class TestInheritedValuesOfMoreThanOneType:
    """A plain Pydantic base can declare item types that Protean refuses on an element."""

    @pytest.fixture(scope="class")
    def domain(self):
        domain = Domain(name="Mixed Values")
        try:
            for cls in (Shipment, ReadingTaken):
                domain.register(cls)
            domain.init(traverse=False)
            yield domain
        finally:
            domain.close()

    @pytest.fixture(scope="class")
    def ir(self, domain):
        return domain.to_ir()

    @pytest.fixture(scope="class")
    def schema(self, ir):
        return generate_schemas(ir)[fqn_of(ReadingTaken)]

    @pytest.fixture
    def payload(self, domain):
        with domain.domain_context():
            payload = ReadingTaken(
                codes={"a": "x", "b": 1},
                maybe={"a": "x", "b": None},
                aliased={"a": "x"},
                annotated={"a": "x", "b": 1},
                literals={"a": "x"},
                grades={"a": Grade.OTHER},
                items=["x", 1],
                loose={"a": {"b": 1}},
                counts={"a": 1},
            ).to_dict()
        payload.pop("_metadata")
        return payload

    def test_the_ir_lists_every_type(self, ir):
        fields = ir["clusters"][fqn_of(Shipment)]["events"][fqn_of(ReadingTaken)][
            "fields"
        ]
        for name in (
            "codes",
            "maybe",
            "aliased",
            "annotated",
            "literals",
            "grades",
            "items",
        ):
            assert fields[name]["content_types"] == ["Integer", "String"]
        assert fields["loose"]["content_types"] == ["Integer", "dict"]
        assert "content_types" not in fields["counts"]

    @pytest.mark.parametrize(
        "name", ["codes", "aliased", "annotated", "literals", "grades"]
    )
    def test_a_dict_value_matches_any_of_its_types(self, schema, name):
        values = schema["properties"][name]["additionalProperties"]
        assert values == INTEGER_OR_STRING

    def test_a_list_item_matches_any_of_its_types(self, schema):
        assert schema["properties"]["items"]["items"] == INTEGER_OR_STRING

    def test_a_type_with_no_schema_leaves_the_values_open(self, schema):
        assert "additionalProperties" not in schema["properties"]["loose"]

    def test_the_serialized_payload_validates(self, schema, payload):
        assert payload["codes"] == {"a": "x", "b": 1}
        assert payload["grades"] == {"a": "other"}
        jsonschema.Draft202012Validator(schema).validate(payload)

    @pytest.mark.parametrize(("name", "value"), [("codes", None), ("maybe", 1.5)])
    def test_a_value_of_no_listed_type_is_rejected(self, schema, payload, name, value):
        payload[name] = {"a": value}
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.Draft202012Validator(schema).validate(payload)


@pytest.mark.no_test_domain
class TestRefAndDefs:
    @pytest.fixture(autouse=True)
    def setup(self):
        ir = _ir_for(build_cluster_test_domain)
        flat = {}
        for cluster in ir.get("clusters", {}).values():
            agg = cluster.get("aggregate", {})
            if agg.get("fqn"):
                flat[agg["fqn"]] = agg
            for section in ("entities", "value_objects"):
                flat.update(cluster.get(section, {}))

        element = _find_element(ir, "Order")
        self.schema = generate_element_schema(element, all_elements=flat)

    def test_value_object_ref(self):
        p = self.schema["properties"]["shipping_address"]
        # An optional value object field is an anyOf with null.
        assert "anyOf" in p
        ref_schema = p["anyOf"][0]
        assert ref_schema["$ref"] == _ref(
            local_fqn(build_cluster_test_domain, "ShippingAddress")
        )
        assert p["anyOf"][1] == {"type": "null"}

    def test_has_many_ref(self):
        p = self.schema["properties"]["items"]
        # A has_many field holds a list, never ``None``.
        target = local_fqn(build_cluster_test_domain, "LineItem")
        assert p == {"items": {"$ref": _ref(target)}, "type": "array"}

    def test_defs_shipping_address(self):
        defs = self.schema["$defs"]
        assert local_fqn(build_cluster_test_domain, "ShippingAddress") in defs
        sa = defs[local_fqn(build_cluster_test_domain, "ShippingAddress")]
        assert sa["type"] == "object"
        assert "street" in sa["properties"]
        assert "city" in sa["properties"]

    def test_defs_line_item(self):
        defs = self.schema["$defs"]
        assert local_fqn(build_cluster_test_domain, "LineItem") in defs
        li = defs[local_fqn(build_cluster_test_domain, "LineItem")]
        assert li["type"] == "object"
        assert "product_name" in li["properties"]
        assert "quantity" in li["properties"]

    def test_defs_keys_sorted(self):
        defs = self.schema["$defs"]
        assert list(defs.keys()) == sorted(defs.keys())


@pytest.mark.no_test_domain
class TestHasOneRef:
    def test_has_one_produces_ref(self):
        ir = _ir_for(build_extended_field_test_domain)
        flat = {}
        for cluster in ir.get("clusters", {}).values():
            agg = cluster.get("aggregate", {})
            if agg.get("fqn"):
                flat[agg["fqn"]] = agg
            for section in ("entities", "value_objects"):
                flat.update(cluster.get(section, {}))

        element = _find_element(ir, "Catalog")
        schema = generate_element_schema(element, all_elements=flat)

        # HasOne is optional, so its schema is an anyOf with null.
        p = schema["properties"]["featured"]
        assert "anyOf" in p
        assert p["anyOf"][0]["$ref"] == _ref(
            local_fqn(build_extended_field_test_domain, "FeaturedItem")
        )
        assert p["anyOf"][1] == {"type": "null"}


@pytest.mark.no_test_domain
class TestOptionalFields:
    @pytest.fixture(autouse=True)
    def setup(self):
        ir = _ir_for(build_cluster_test_domain)
        element = _find_element(ir, "Order")
        self.schema = generate_element_schema(element)
        self.props = self.schema["properties"]

    def test_optional_float_uses_anyof(self):
        p = self.props["total"]
        assert "anyOf" in p
        types = [s.get("type") for s in p["anyOf"]]
        assert "number" in types
        assert "null" in types

    def test_required_string_no_anyof(self):
        p = self.props["customer_name"]
        assert "anyOf" not in p
        assert p["type"] == "string"

    def test_identifier_no_anyof(self):
        p = self.props["id"]
        assert "anyOf" not in p


@pytest.mark.no_test_domain
class TestRequiredList:
    def test_required_holds_only_required_fields_in_sorted_order(self):
        ir = _ir_for(build_cluster_test_domain)
        element = _find_element(ir, "Order")
        schema = generate_element_schema(element)
        assert "customer_name" in schema["required"]
        assert "id" in schema["required"]
        assert schema["required"] == sorted(schema["required"])
        assert "total" not in schema["required"]
        assert "shipping_address" not in schema["required"]


@pytest.mark.no_test_domain
class TestConstraints:
    @pytest.fixture(autouse=True)
    def setup(self):
        ir = _ir_for(build_cluster_test_domain)
        flat = {}
        for cluster in ir.get("clusters", {}).values():
            agg = cluster.get("aggregate", {})
            if agg.get("fqn"):
                flat[agg["fqn"]] = agg
            for section in ("entities", "value_objects"):
                flat.update(cluster.get(section, {}))
        self.ir = ir
        self.flat = flat

    def test_max_length(self):
        element = _find_element(self.ir, "Order")
        schema = generate_element_schema(element, all_elements=self.flat)
        p = schema["properties"]["customer_name"]
        assert p["maxLength"] == 100

    def test_min_value(self):
        element = _find_element(self.ir, "Order")
        schema = generate_element_schema(element, all_elements=self.flat)
        p = schema["properties"]["total"]
        inner = p["anyOf"][0]
        assert inner["minimum"] == 0.0

    def test_min_length(self):
        ir = _ir_for(build_via_and_min_length_domain)
        element = _find_element(ir, "Author")
        schema = generate_element_schema(element)
        p = schema["properties"]["name"]
        assert p["minLength"] == 3


@pytest.mark.no_test_domain
class TestStatusFieldSchema:
    @pytest.fixture(autouse=True)
    def setup(self):
        ir = _ir_for(build_status_field_domain)
        element = _find_element(ir, "Order")
        self.schema = generate_element_schema(element)
        self.props = self.schema["properties"]

    def test_status_enum(self):
        p = self.props["status"]
        assert "anyOf" not in p
        assert "DRAFT" in p["enum"]
        assert "PLACED" in p["enum"]

    def test_status_default(self):
        p = self.props["status"]
        assert p["default"] == "DRAFT"


class GaugeWithIntegerChoices(Aggregate):
    size = Integer(choices=[10, 2, 4], required=True)


@pytest.mark.no_test_domain
class TestNumericChoicesSchema:
    @pytest.fixture(autouse=True)
    def setup(self):
        domain = Domain(name="NumericChoicesSchema", root_path=".")
        try:
            domain.register(GaugeWithIntegerChoices)

            domain.init(traverse=False)
            element = _find_element(
                IRBuilder(domain).build(), "GaugeWithIntegerChoices"
            )
            self.prop = generate_element_schema(element)["properties"]["size"]
        finally:
            domain.close()

    def test_enum_lists_integers(self):
        assert self.prop["enum"] == [2, 4, 10]
        assert all(type(v) is int for v in self.prop["enum"])

    def test_enum_accepts_an_integer_choice(self):
        jsonschema.validate(10, self.prop)

    def test_enum_rejects_the_choice_as_a_string(self):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate("10", self.prop)


class Gauge(Aggregate):
    ratio = Float(choices=[1.0, 0.5], required=True)


@pytest.mark.no_test_domain
class TestWholeNumberFloatChoicesSchema:
    def test_enum_accepts_a_float_choice(self):
        domain = Domain(name="MixedNumericChoicesSchema", root_path=".")
        try:
            domain.register(Gauge)

            domain.init(traverse=False)
            element = _find_element(IRBuilder(domain).build(), "Gauge")
            prop = generate_element_schema(element)["properties"]["ratio"]
            assert prop["enum"] == [0.5, 1.0]
            assert [type(v) for v in prop["enum"]] == [float, float]
            jsonschema.validate(0.5, prop)
        finally:
            domain.close()


@pytest.mark.no_test_domain
class TestExtensionMetadata:
    def test_aggregate_extensions(self):
        ir = _ir_for(build_cluster_test_domain)
        element = _find_element(ir, "Order")
        schema = generate_element_schema(element)
        assert schema["x-protean-element-type"] == "aggregate"
        assert "Order" in schema["x-protean-fqn"]
        assert "x-protean-identity-field" in schema

    def test_command_extensions(self):
        ir = _ir_for(build_command_event_test_domain)
        element = _find_element(ir, "PlaceOrder")
        schema = generate_element_schema(element)
        assert schema["x-protean-element-type"] == "command"
        assert "x-protean-version" in schema
        assert schema["x-protean-version"] == 1
        assert "x-protean-type" in schema
        assert "x-protean-aggregate" in schema

    def test_event_extensions(self):
        ir = _ir_for(build_command_event_test_domain)
        element = _find_element(ir, "OrderPlaced")
        schema = generate_element_schema(element)
        assert schema["x-protean-element-type"] == "event"
        assert schema["x-protean-version"] == 1

    def test_fact_event_extension(self):
        ir = _ir_for(build_command_event_test_domain)
        element = _find_element(ir, "OrderFactEvent")
        schema = generate_element_schema(element)
        assert schema.get("x-protean-is-fact-event") is True
        assert schema.get("x-protean-auto-generated") is True

    def test_value_object_extensions(self):
        ir = _ir_for(build_cluster_test_domain)
        element = _find_element(ir, "ShippingAddress")
        schema = generate_element_schema(element)
        assert schema["x-protean-element-type"] == "value_object"


@pytest.mark.no_test_domain
class TestDefaultValues:
    @pytest.mark.parametrize(
        ("field", "expected"), [("is_active", True), ("score", 0.0)]
    )
    def test_literal_default_is_written(self, field, expected):
        ir = _ir_for(build_field_test_domain)
        element = _find_element(ir, "Product")
        schema = generate_element_schema(element)
        default = schema["properties"][field]["default"]
        assert default == expected
        assert type(default) is type(expected)

    def test_callable_default_omitted(self):
        ir = _ir_for(build_extended_field_test_domain)
        element = _find_element(ir, "Catalog")
        schema = generate_element_schema(element)
        p = schema["properties"]["items_cache"]
        assert "default" not in p
        assert "<callable>" not in json.dumps(p)


@pytest.mark.no_test_domain
class TestFieldDescriptions:
    def test_description_present(self):
        ir = _ir_for(build_extended_field_test_domain)
        element = _find_element(ir, "Catalog")
        schema = generate_element_schema(element)
        p = schema["properties"]["name"]
        assert p.get("description") == "Catalog name"

    def test_description_absent_when_not_set(self):
        ir = _ir_for(build_extended_field_test_domain)
        element = _find_element(ir, "Catalog")
        schema = generate_element_schema(element)
        p = schema["properties"]["items_cache"]
        assert "description" not in p


@pytest.mark.no_test_domain
class TestReferenceFields:
    def test_reference_is_string(self):
        ir = _ir_for(build_cluster_test_domain)
        # The LineItem entity has a generated reference to Order.
        element = _find_element(ir, "LineItem")
        schema = generate_element_schema(element)
        # A reference holds the foreign key value, a string.
        ref_field = schema["properties"].get("order")
        if ref_field:
            # An optional reference is an anyOf with null.
            if "anyOf" in ref_field:
                types = [s.get("type") for s in ref_field["anyOf"]]
                assert "string" in types
            else:
                assert ref_field["type"] == "string"


@pytest.mark.no_test_domain
class TestGenerateSchemas:
    @pytest.fixture(autouse=True)
    def setup(self):
        ir = _ir_for(build_cluster_test_domain)
        self.schemas = generate_schemas(ir)

    def test_returns_dict(self):
        assert isinstance(self.schemas, dict)

    @pytest.mark.parametrize("name", ["Order", "LineItem", "ShippingAddress"])
    def test_includes_each_data_element(self, name):
        found = any(name in fqn and "Memory" not in fqn for fqn in self.schemas)
        assert found, f"{name} not found in schemas: {list(self.schemas.keys())}"

    def test_fqns_sorted(self):
        keys = list(self.schemas.keys())
        assert keys == sorted(keys)

    def test_each_schema_has_dialect(self):
        for fqn, schema in self.schemas.items():
            assert "$schema" in schema, f"Missing $schema in {fqn}"

    def test_does_not_include_handlers(self):
        for fqn in self.schemas:
            schema = self.schemas[fqn]
            elem_type = schema.get("x-protean-element-type", "")
            assert elem_type in (
                "aggregate",
                "entity",
                "value_object",
                "command",
                "event",
                "projection",
            ), f"Unexpected element type {elem_type!r} for {fqn}"


@pytest.mark.no_test_domain
class TestGenerateSchemasWithCommandsEvents:
    @pytest.fixture(autouse=True)
    def setup(self):
        ir = _ir_for(build_command_event_test_domain)
        self.schemas = generate_schemas(ir)

    @pytest.mark.parametrize("name", ["PlaceOrder", "OrderPlaced"])
    def test_includes_commands_and_events(self, name):
        assert any(name in fqn for fqn in self.schemas)


@pytest.mark.no_test_domain
class TestDeterminism:
    def test_same_ir_same_schema(self):
        ir1 = _ir_for(build_cluster_test_domain)
        ir2 = _ir_for(build_cluster_test_domain)
        schemas1 = generate_schemas(ir1)
        schemas2 = generate_schemas(ir2)
        assert json.dumps(schemas1, sort_keys=True) == json.dumps(
            schemas2, sort_keys=True
        )

    def test_single_element_deterministic(self):
        ir = _ir_for(build_cluster_test_domain)
        element = _find_element(ir, "Order")
        s1 = generate_element_schema(element)
        s2 = generate_element_schema(element)
        assert s1 == s2


@pytest.mark.no_test_domain
class TestIntegrationDomain:
    @pytest.fixture(autouse=True)
    def setup(self):
        ir = _ir_for(build_integration_domain)
        self.schemas = generate_schemas(ir)
        self.ir = ir

    def test_projection_is_included_with_its_element_type(self):
        projections = [s for fqn, s in self.schemas.items() if "OrderDashboard" in fqn]
        assert projections
        for schema in projections:
            assert schema["x-protean-element-type"] == "projection"

    def test_nested_vo_in_entity(self):
        flat = {}
        for cluster in self.ir.get("clusters", {}).values():
            agg = cluster.get("aggregate", {})
            if agg.get("fqn"):
                flat[agg["fqn"]] = agg
            for section in ("entities", "value_objects"):
                flat.update(cluster.get(section, {}))

        element = _find_element(self.ir, "LineItem")
        schema = generate_element_schema(element, all_elements=flat)
        assert "$defs" in schema
        assert local_fqn(build_integration_domain, "Money") in schema["$defs"]

    def test_all_schemas_json_serializable(self):
        for schema in self.schemas.values():
            json_str = json.dumps(schema)
            assert json.loads(json_str) == schema


@pytest.mark.no_test_domain
class TestMinimalElementsAndFieldShapes:
    def test_element_without_fields(self):
        element = {"element_type": "AGGREGATE", "name": "Empty", "fqn": "app.Empty"}
        schema = generate_element_schema(element)
        assert schema["type"] == "object"
        assert schema["properties"] == {}
        assert "required" not in schema

    def test_element_without_name(self):
        element = {"fields": {}, "fqn": "app.Anon", "element_type": "COMMAND"}
        schema = generate_element_schema(element)
        assert "title" not in schema

    def test_no_defs_when_no_refs(self):
        ir = _ir_for(build_command_event_test_domain)
        element = _find_element(ir, "PlaceOrder")
        schema = generate_element_schema(element)
        assert "$defs" not in schema

    def test_ref_without_all_elements(self):
        ir = _ir_for(build_cluster_test_domain)
        element = _find_element(ir, "Order")
        schema = generate_element_schema(element, all_elements=None)
        assert schema["$defs"]
        for def_schema in schema["$defs"].values():
            assert def_schema == {"type": "object"}

    @pytest.mark.parametrize(
        ("field", "expected"),
        [
            ({"kind": "standard", "type": "List"}, {"type": "array"}),
            (
                {"kind": "standard", "type": "List", "content_type": "UnknownType"},
                {"type": "array"},
            ),
            ({"kind": "auto", "type": "Auto"}, {"type": "string"}),
        ],
        ids=[
            "list-without-content-type",
            "list-with-unmapped-content-type",
            "auto",
        ],
    )
    def test_field_maps_to_exact_schema(self, field, expected):
        assert _field_to_schema(field) == expected

    def test_value_object_list_produces_array_with_ref(self):
        field = {"kind": "value_object_list", "target": "app.Money"}
        schema = _field_to_schema(field)
        assert schema["type"] == "array"
        assert schema["items"]["$ref"] == "#/$defs/app.Money"

    def test_published_event_extension(self):
        ir = _ir_for(build_published_event_domain)
        element = _find_element(ir, "AccountCreated")
        schema = generate_element_schema(element)
        assert schema.get("x-protean-published") is True

    def test_cyclic_reference_does_not_recurse(self):
        all_elements = {
            "app.A": {
                "fields": {
                    "b": {"kind": "value_object", "target": "app.B"},
                },
            },
            "app.B": {
                "fields": {
                    "a": {"kind": "has_one", "target": "app.A"},
                },
            },
        }
        # The call raises RecursionError when the cycle guard fails.
        defs = _collect_defs(all_elements["app.A"]["fields"], all_elements)
        assert "app.B" in defs
        assert "app.A" in defs


class Tally(Aggregate):
    count: int = 0
    named: str = "x"
    odd: str | None = "a"
    opt: str | None = None
    tags: list[str] = field(default_factory=list)
    marks = HasMany("TallyMark")


class TallyMark(Entity, part_of=Tally):
    label: str
    tally = Reference(Tally)


class TestNullBranch:
    """Only a field that accepts ``None``, or a reference, gets a null branch."""

    @pytest.fixture
    def schemas(self, test_domain):
        test_domain.register(Tally)
        test_domain.register(TallyMark)
        test_domain.init(traverse=False)
        return generate_schemas(test_domain.to_ir())

    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("count", {"default": 0, "type": "integer"}),
            ("named", {"default": "x", "minLength": 1, "type": "string"}),
            (
                "odd",
                {"anyOf": [{"type": "string"}, {"type": "null"}], "default": "a"},
            ),
            ("opt", {"anyOf": [{"type": "string"}, {"type": "null"}]}),
            ("tags", {"items": {"type": "string"}, "type": "array"}),
        ],
    )
    def test_a_field(self, schemas, name, expected):
        assert schemas[fqn_of(Tally)]["properties"][name] == expected

    def test_a_has_many_field_has_none(self, schemas):
        assert schemas[fqn_of(Tally)]["properties"]["marks"] == {
            "items": {"$ref": _ref(fqn_of(TallyMark))},
            "type": "array",
        }

    def test_a_reference_keeps_its_own(self, schemas):
        expected = {"anyOf": [{"type": "string"}, {"type": "null"}]}

        assert schemas[fqn_of(TallyMark)]["properties"]["tally"] == expected
        nested = schemas[fqn_of(Tally)]["$defs"][fqn_of(TallyMark)]
        assert nested["properties"]["tally"] == expected
