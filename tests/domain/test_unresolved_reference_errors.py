import pytest

from protean import Aggregate, Entity, Event, Projector, Query
from protean.domain import Domain
from protean.exceptions import ConfigurationError
from protean.fields import field
from protean.fields.association import _Reference


class Catalog(Aggregate):
    name: str | None = field(max_length=100, default=None)
    items: list["CatalogItem"] = field(default_factory=list)  # noqa: F821


class Invoice(Aggregate):
    number: str | None = field(max_length=50, default=None)
    details: "InvoiceDetail | None" = None  # noqa: F821


class Order(Aggregate):
    name: str | None = field(max_length=100, default=None)
    items: list["LineItem"] = field(default_factory=list)


class LineItem(Entity, part_of=Order):
    sku: str | None = field(max_length=50, default=None)
    supplier = _Reference("Supplier")  # Supplier is never registered.


class Product(Aggregate):
    name: str | None = field(max_length=100, default=None)
    price: "Money | None" = None  # noqa: F821


class Orphan(Entity, part_of="MissingAggregate"):
    name: str | None = field(max_length=100, default=None)


class SomethingHappened(Event, part_of="GhostAggregate"):
    data: str | None = None


class SomeAggregate(Aggregate):
    name: str | None = field(max_length=100, default=None)


class StaleProjector(
    Projector,
    projector_for="MissingProjection",
    stream_categories=["some_aggregate"],
):
    pass


class FindStuff(Query, part_of="MissingProjection"):
    keyword: str | None = None


class Shipment(Aggregate):
    tracking: str | None = field(max_length=100, default=None)
    items: list["ShipmentItem"] = field(default_factory=list)  # noqa: F821
    destination: "Address | None" = None  # noqa: F821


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
            assert "type annotation" in msg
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
            assert "type annotation" in msg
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
            assert "via a parent link" in msg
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
            assert "type annotation" in msg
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
