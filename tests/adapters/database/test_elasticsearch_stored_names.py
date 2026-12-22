"""An Elasticsearch model built from a declared model that renames fields, read with no server."""

from collections.abc import Iterator

import pytest

from protean import Aggregate, DatabaseModel, Domain, ValueObject
from protean.adapters.database.elasticsearch import ESDatabase
from protean.exceptions import IncorrectUsageError
from protean.fields import String
from protean.fields import ValueObject as ValueObjectField


class Address(ValueObject):
    city = String(max_length=50)


class Shipment(Aggregate):
    name = String(max_length=50)
    address = ValueObjectField(Address)


class ShipmentModel(
    DatabaseModel,
    part_of=Shipment,
    database_type="elasticsearch",
    schema_name="renamed_shipments",
):
    name = "full_name"
    address_city = "town"


@pytest.fixture
def model_cls() -> Iterator[type]:
    """Yield the model ``ESDatabase`` builds from ``ShipmentModel``.

    Building the provider creates the client and opens no connection.
    """
    domain = Domain(name="Renamed Elasticsearch fields")
    domain.register(Shipment)
    domain.register(ShipmentModel)
    domain.init(traverse=False)
    config = {"provider": "elasticsearch", "database_uri": {"hosts": ["localhost"]}}
    provider = ESDatabase("default", domain, config)
    with domain.domain_context():
        yield provider.model_for(Shipment, ShipmentModel)
    domain.close()


@pytest.mark.no_test_domain
class TestStoredNames:
    def test_from_entity_writes_each_stored_name(self, model_cls):
        shipment = Shipment(name="Kit", address=Address(city="Pune"))

        document = model_cls.from_entity(shipment).to_dict()

        assert document["full_name"] == "Kit"
        assert document["town"] == "Pune"
        assert "name" not in document
        assert "address_city" not in document

    def test_to_entity_reads_each_stored_name(self, model_cls):
        shipment = Shipment(name="Kit", address=Address(city="Pune"))

        loaded = model_cls.to_entity(model_cls.from_entity(shipment))

        assert loaded.name == "Kit"
        assert loaded.address == Address(city="Pune")

    def test_to_records_reads_each_stored_name(self, model_cls):
        shipment = Shipment(name="Kit", address=Address(city="Pune"))

        [record] = model_cls.to_records(
            [model_cls.from_entity(shipment)], ["name", "address_city"]
        )

        assert record.name == "Kit"
        assert record.address_city == "Pune"

    def test_the_index_maps_each_stored_name(self, model_cls):
        properties = model_cls._index.to_dict()["mappings"]["properties"]

        assert "full_name" in properties
        assert "town" in properties
        assert "name" not in properties
        assert "address_city" not in properties


@pytest.mark.no_test_domain
class TestTheVersionName:
    def test_a_rename_to_entity_version_is_refused(self):
        class VersionedModel(
            DatabaseModel, part_of=Shipment, database_type="elasticsearch"
        ):
            name = "entity_version"

        domain = Domain(name="Version rename")
        try:
            domain.register(Shipment)
            with pytest.raises(IncorrectUsageError) as exc:
                domain.register(VersionedModel)
        finally:
            domain.close()
        message = str(exc.value)
        assert "`VersionedModel`" in message
        assert "`name`" in message
        assert "`entity_version`" in message
