import pytest
from jsonschema import ValidationError, validate

from protean import Aggregate, Event, Upcaster
from protean.domain import Domain
from protean.fields import String
from protean.ir import load_schema
from protean.ir.builder import IRBuilder


class Order(Aggregate, event_sourced=True):
    name = String()


class OrderPlaced(Event, part_of=Order):
    __version__ = 2
    name = String()


class UpcastOrderPlacedV1ToV2(
    Upcaster,
    event_type=OrderPlaced,
    from_version=1,
    to_version=2,
):
    def upcast(self, data):
        return data


@pytest.fixture
def ir():
    domain = Domain(name="UpcasterSchema", root_path=".")
    try:
        domain.register(Order)
        domain.register(OrderPlaced)
        domain.register(UpcastOrderPlacedV1ToV2)

        domain.init(traverse=False)
        return IRBuilder(domain).build()
    finally:
        domain.close()


@pytest.mark.no_test_domain
class TestUpcastersSchema:
    def test_ir_with_upcasters_validates(self, ir):
        assert ir["upcasters"] == {
            "OrderPlaced": [{"from_version": 1, "to_version": 2}]
        }
        validate(instance=ir, schema=load_schema())

    def test_string_version_fails_validation(self, ir):
        ir["upcasters"]["OrderPlaced"][0]["from_version"] = "1"

        with pytest.raises(ValidationError):
            validate(instance=ir, schema=load_schema())

    def test_edge_without_to_version_fails_validation(self, ir):
        del ir["upcasters"]["OrderPlaced"][0]["to_version"]

        with pytest.raises(ValidationError):
            validate(instance=ir, schema=load_schema())

    def test_version_zero_fails_validation(self, ir):
        ir["upcasters"]["OrderPlaced"][0]["from_version"] = 0

        with pytest.raises(ValidationError):
            validate(instance=ir, schema=load_schema())

    def test_empty_edge_list_fails_validation(self, ir):
        ir["upcasters"]["OrderPlaced"] = []

        with pytest.raises(ValidationError):
            validate(instance=ir, schema=load_schema())

    def test_edge_with_an_extra_key_fails_validation(self, ir):
        ir["upcasters"]["OrderPlaced"][0]["upcaster"] = "UpcastOrderPlacedV1ToV2"

        with pytest.raises(ValidationError):
            validate(instance=ir, schema=load_schema())
