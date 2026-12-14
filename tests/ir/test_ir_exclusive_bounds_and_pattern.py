"""``greater_than``, ``less_than`` and ``pattern`` in the IR and the JSON Schema."""

from decimal import Decimal

import pytest
from jsonschema import validate

from protean.core.aggregate import BaseAggregate
from protean.fields import field
from protean.ir import load_schema
from protean.ir.builder import IRBuilder
from protean.ir.generators.schema import generate_element_schema
from protean.utils import fqn

SKU = r"[A-Z]{3}-\d{3}"


class Product(BaseAggregate):
    count: int = field(less_than=10)
    unit_price: Decimal = field(greater_than=Decimal(0))
    weight: float = field(greater_than=0.5)
    price_cap: Decimal = field(less_than=Decimal("9.50"))
    sku: str = field(pattern=SKU)
    name: str = field(max_length=50)


@pytest.fixture
def ir(test_domain):
    test_domain.register(Product)
    test_domain.init(traverse=False)
    return IRBuilder(test_domain).build()


@pytest.fixture
def fields(ir):
    return ir["clusters"][fqn(Product)]["aggregate"]["fields"]


@pytest.fixture
def properties(ir):
    element = ir["clusters"][fqn(Product)]["aggregate"]
    return generate_element_schema(element)["properties"]


def _schema_of(prop: dict) -> dict:
    """Return the non-null branch of an optional property."""
    if "anyOf" in prop:
        return next(s for s in prop["anyOf"] if s.get("type") != "null")
    return prop


class TestIRCarriesTheNewKeys:
    def test_less_than_is_written_and_max_value_is_absent(self, fields):
        assert fields["count"]["less_than"] == 10
        assert "max_value" not in fields["count"]

    def test_a_decimal_bound_is_a_decimal_string(self, fields):
        assert fields["unit_price"]["greater_than"] == "0"
        assert "min_value" not in fields["unit_price"]

    def test_a_decimal_less_than_is_a_decimal_string(self, fields):
        assert fields["price_cap"]["less_than"] == "9.50"
        assert "max_value" not in fields["price_cap"]

    def test_a_float_bound_is_a_number(self, fields):
        assert fields["weight"]["greater_than"] == 0.5

    def test_pattern_is_the_declared_text(self, fields):
        assert fields["sku"]["pattern"] == SKU

    def test_the_keys_appear_only_when_declared(self, fields):
        assert fields["name"]["max_length"] == 50
        for key in ("greater_than", "less_than", "pattern"):
            assert key not in fields["name"]

    def test_the_checksum_is_stable_across_builds(self, test_domain, ir):
        assert IRBuilder(test_domain).build()["checksum"] == ir["checksum"]

    def test_the_ir_validates_against_the_schema(self, ir):
        validate(instance=ir, schema=load_schema())


class TestJSONSchemaCarriesTheNewKeys:
    def test_less_than_becomes_exclusive_maximum(self, properties):
        count = _schema_of(properties["count"])
        assert count["exclusiveMaximum"] == 10
        assert "maximum" not in count

    def test_greater_than_becomes_exclusive_minimum(self, properties):
        weight = _schema_of(properties["weight"])
        assert weight["exclusiveMinimum"] == 0.5
        assert "minimum" not in weight

    def test_a_decimal_bound_is_left_out(self, properties):
        unit_price = _schema_of(properties["unit_price"])
        assert "exclusiveMinimum" not in unit_price

    def test_pattern_is_anchored(self, properties):
        assert _schema_of(properties["sku"])["pattern"] == f"^(?:{SKU})$"

    def test_an_undeclared_field_has_no_new_keys(self, properties):
        name = _schema_of(properties["name"])
        for key in ("exclusiveMinimum", "exclusiveMaximum", "pattern"):
            assert key not in name


@pytest.mark.no_test_domain
class TestSchemaFileListsTheNewKeys:
    @pytest.fixture
    def definitions(self):
        schema = load_schema()
        return schema.get("$defs") or schema["definitions"]

    @pytest.mark.parametrize("definition", ["field_standard", "field_custom"])
    @pytest.mark.parametrize("key", ["greater_than", "less_than"])
    def test_bounds_take_a_number_or_a_decimal_string(
        self, definitions, definition, key
    ):
        assert definitions[definition]["properties"][key]["type"] == [
            "number",
            "string",
        ]

    def test_field_standard_lists_pattern(self, definitions):
        assert (
            definitions["field_standard"]["properties"]["pattern"]["type"] == "string"
        )

    @pytest.mark.parametrize("definition", ["field_standard", "field_custom"])
    def test_a_non_decimal_field_takes_a_number_only(self, definitions, definition):
        then = definitions[definition]["then"]["properties"]
        assert then["greater_than"] == {"type": "number"}
        assert then["less_than"] == {"type": "number"}
