import pytest

from protean import Aggregate, Entity, Event, Projector, Query
from protean.domain import Domain
from protean.exceptions import ConfigurationError
from protean.fields import HasMany, HasOne, Reference, String, ValueObject


class Catalog(Aggregate):
    name: String(max_length=100)
    items = HasMany("CatalogItem")


class Invoice(Aggregate):
    number: String(max_length=50)
    details = HasOne("InvoiceDetail")


class Order(Aggregate):
    name: String(max_length=100)
    items = HasMany("LineItem")


class LineItem(Entity, part_of=Order):
    sku: String(max_length=50)
    order = Reference("Order")
    supplier = Reference("Supplier")  # Supplier is never registered.


class Product(Aggregate):
    name: String(max_length=100)
    price = ValueObject("Money")


class Orphan(Entity, part_of="MissingAggregate"):
    name: String(max_length=100)


class SomethingHappened(Event, part_of="GhostAggregate"):
    data: String()


class SomeAggregate(Aggregate):
    name: String(max_length=100)


class StaleProjector(
    Projector,
    projector_for="MissingProjection",
    stream_categories=["some_aggregate"],
):
    pass


class FindStuff(Query, part_of="MissingProjection"):
    keyword = String()


class Shipment(Aggregate):
    tracking: String(max_length=100)
    items = HasMany("ShipmentItem")
    destination = ValueObject("Address")


class TestUnresolvedHasMany:
    @pytest.mark.no_test_domain
    def test_has_many_to_unknown_entity(self):
        domain = Domain(__name__, "Tests")
        try:
            domain.register(Catalog)

            with pytest.raises(ConfigurationError) as exc:
                domain.init(traverse=False)

            msg = exc.value.args[0]["element"]
            assert "Unresolved references" in msg
            assert "Catalog.items" in msg
            assert "CatalogItem" in msg
            assert "HasMany" in msg
        finally:
            domain.close()


class TestUnresolvedHasOne:
    @pytest.mark.no_test_domain
    def test_has_one_to_unknown_entity(self):
        domain = Domain(__name__, "Tests")
        try:
            domain.register(Invoice)

            with pytest.raises(ConfigurationError) as exc:
                domain.init(traverse=False)

            msg = exc.value.args[0]["element"]
            assert "Unresolved references" in msg
            assert "Invoice.details" in msg
            assert "InvoiceDetail" in msg
            assert "HasOne" in msg
        finally:
            domain.close()


class TestUnresolvedReference:
    @pytest.mark.no_test_domain
    def test_reference_to_unknown_aggregate(self):
        domain = Domain(__name__, "Tests")
        try:
            domain.register(Order)
            domain.register(LineItem)

            with pytest.raises(ConfigurationError) as exc:
                domain.init(traverse=False)

            msg = exc.value.args[0]["element"]
            assert "Unresolved references" in msg
            assert "LineItem.supplier" in msg
            assert "Supplier" in msg
            assert "Reference" in msg
        finally:
            domain.close()


class TestUnresolvedValueObject:
    @pytest.mark.no_test_domain
    def test_value_object_to_unknown_class(self):
        domain = Domain(__name__, "Tests")
        try:
            domain.register(Product)

            with pytest.raises(ConfigurationError) as exc:
                domain.init(traverse=False)

            msg = exc.value.args[0]["element"]
            assert "Unresolved references" in msg
            assert "Product.price" in msg
            assert "Money" in msg
            assert "ValueObject" in msg
        finally:
            domain.close()


class TestUnresolvedPartOf:
    @pytest.mark.no_test_domain
    def test_entity_part_of_unknown_aggregate(self):
        domain = Domain(__name__, "Tests")
        try:
            domain.register(Orphan)

            with pytest.raises(ConfigurationError) as exc:
                domain.init(traverse=False)

            msg = exc.value.args[0]["element"]
            assert "Unresolved references" in msg
            assert "Orphan" in msg
            assert "MissingAggregate" in msg
            assert "part_of" in msg
        finally:
            domain.close()

    @pytest.mark.no_test_domain
    def test_event_part_of_unknown_aggregate(self):
        domain = Domain(__name__, "Tests")
        try:
            domain.register(SomethingHappened)

            with pytest.raises(ConfigurationError) as exc:
                domain.init(traverse=False)

            msg = exc.value.args[0]["element"]
            assert "Unresolved references" in msg
            assert "SomethingHappened" in msg
            assert "GhostAggregate" in msg
            assert "part_of" in msg
        finally:
            domain.close()


class TestUnresolvedProjectorFor:
    @pytest.mark.no_test_domain
    def test_projector_for_unknown_projection(self):
        domain = Domain(__name__, "Tests")
        try:
            domain.register(SomeAggregate)
            domain.register(StaleProjector)

            with pytest.raises(ConfigurationError) as exc:
                domain.init(traverse=False)

            msg = exc.value.args[0]["element"]
            assert "Unresolved references" in msg
            assert "StaleProjector" in msg
            assert "MissingProjection" in msg
            assert "projector_for" in msg
        finally:
            domain.close()


class TestUnresolvedQueryPartOf:
    @pytest.mark.no_test_domain
    def test_query_part_of_unknown_projection(self):
        domain = Domain(__name__, "Tests")
        try:
            domain.register(FindStuff)

            with pytest.raises(ConfigurationError) as exc:
                domain.init(traverse=False)

            msg = exc.value.args[0]["element"]
            assert "Unresolved references" in msg
            assert "FindStuff" in msg
            assert "MissingProjection" in msg
            assert "part_of" in msg
        finally:
            domain.close()


class TestMultipleUnresolvedReferences:
    @pytest.mark.no_test_domain
    def test_multiple_unresolved_are_listed_together(self):
        domain = Domain(__name__, "Tests")
        try:
            domain.register(Shipment)

            with pytest.raises(ConfigurationError) as exc:
                domain.init(traverse=False)

            msg = exc.value.args[0]["element"]
            assert "Unresolved references" in msg
            # The message joins the unresolved references with semicolons.
            assert "ShipmentItem" in msg
            assert "Address" in msg

            assert "Shipment.items" in msg
            assert "Shipment.destination" in msg
        finally:
            domain.close()
