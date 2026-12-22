"""Both value object field forms store one field per inner field on Elasticsearch."""

import pytest

from protean import Aggregate, ValueObject
from protean.fields import Float, String
from protean.fields import ValueObject as ValueObjectField
from tests.shared import provider_adapter


class Location(ValueObject):
    latitude: Float()
    longitude: Float()


class Address(ValueObject):
    city: String(max_length=50)
    location: Location | None = None


class Shipment(Aggregate):
    shipping_address: Address | None = None
    billing_address = ValueObjectField(Address)


@pytest.fixture
def es_domain(test_domain):
    for element_cls in (Location, Address, Shipment):
        test_domain.register(element_cls)
    test_domain.init(traverse=False)
    adapter = provider_adapter(test_domain)
    adapter.create_schema()
    yield test_domain
    adapter.drop_schema()


def _address() -> Address:
    return Address(city="Pune", location=Location(latitude=18.5, longitude=73.8))


def _stored_document(domain, identifier) -> dict:
    model_cls = domain.repository_for(Shipment)._dao.database_model_cls
    conn = domain.databases["default"].get_connection()
    return conn.get(index=model_cls._index._name, id=str(identifier))["_source"]


@pytest.mark.elasticsearch
class TestRoundTrip:
    @pytest.mark.parametrize("field_name", ["shipping_address", "billing_address"])
    def test_value_object_round_trips(self, es_domain, field_name):
        repo = es_domain.repository_for(Shipment)
        shipment = Shipment(**{field_name: _address()})
        repo.add(shipment)

        assert getattr(repo.get(shipment.id), field_name) == _address()

    @pytest.mark.parametrize("field_name", ["shipping_address", "billing_address"])
    def test_store_holds_one_field_per_inner_field(self, es_domain, field_name):
        shipment = Shipment(**{field_name: _address()})
        es_domain.repository_for(Shipment).add(shipment)

        document = _stored_document(es_domain, shipment.id)

        assert document[f"{field_name}_city"] == "Pune"
        assert document[f"{field_name}_location"] == {
            "latitude": 18.5,
            "longitude": 73.8,
        }
        assert field_name not in document
        assert f"{field_name}_location_latitude" not in document
