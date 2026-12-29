import pytest

from protean import Aggregate, Entity
from protean.exceptions import IncorrectUsageError
from protean.fields import field


class Order(Aggregate):
    name: str | None = field(max_length=100, default=None)
    items: list["OrderItem"] = field(default_factory=list)


class OrderItem(Entity, part_of=Order):
    sku: str | None = field(max_length=50, default=None)


class Customer(Aggregate):
    name: str | None = field(max_length=100, default=None)
    addresses: list["Address"] = field(default_factory=list)


class Address(Entity, part_of=Customer):
    city: str | None = field(max_length=100, default=None)


class Invoice(Aggregate):
    total: int | None = None
    # OrderItem belongs to Order, so Invoice cannot hold it.
    line_items: list["OrderItem"] = field(default_factory=list)


class Warehouse(Aggregate):
    name: str | None = field(max_length=100, default=None)
    # Address belongs to Customer, so Warehouse cannot hold it.
    primary_address: "Address | None" = None


class Team(Aggregate):
    name: str | None = field(max_length=100, default=None)
    players: list["Player"] = field(default_factory=list)


class Player(Entity, part_of=Team):
    name: str | None = field(max_length=100, default=None)
    # Address belongs to Customer, so Player in the Team cluster cannot hold it.
    home_address: "Address | None" = None


class Shipment(Aggregate):
    name: str | None = field(max_length=100, default=None)
    # OrderItem belongs to Order, so Shipment cannot hold it.
    contents: list["OrderItem"] = field(default_factory=list)


class TestCrossAggregateHasManyGuard:
    @pytest.mark.no_test_domain
    def test_has_many_targeting_foreign_entity_raises(self):
        from protean import Domain

        domain = Domain(__name__, "Tests")

        try:
            domain.register(Order)
            domain.register(OrderItem)
            domain.register(Invoice)

            with pytest.raises(IncorrectUsageError, match="different aggregate"):
                domain.init(traverse=False)
        finally:
            domain.close()

    def test_has_many_within_same_cluster_is_valid(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderItem)
        test_domain.init(traverse=False)


class TestCrossAggregateHasOneGuard:
    @pytest.mark.no_test_domain
    def test_has_one_targeting_foreign_entity_raises(self):
        from protean import Domain

        domain = Domain(__name__, "Tests")

        try:
            domain.register(Customer)
            domain.register(Address)
            domain.register(Warehouse)

            with pytest.raises(IncorrectUsageError, match="different aggregate"):
                domain.init(traverse=False)
        finally:
            domain.close()

    def test_has_one_within_same_cluster_is_valid(self, test_domain):
        test_domain.register(Customer)
        test_domain.register(Address)
        test_domain.init(traverse=False)


class TestCrossAggregateNestedEntityGuard:
    @pytest.mark.no_test_domain
    def test_nested_entity_with_has_one_to_foreign_entity_raises(self):
        from protean import Domain

        domain = Domain(__name__, "Tests")

        try:
            domain.register(Team)
            domain.register(Player)
            domain.register(Customer)
            domain.register(Address)

            with pytest.raises(IncorrectUsageError, match="different aggregate"):
                domain.init(traverse=False)
        finally:
            domain.close()

    @pytest.mark.no_test_domain
    def test_error_message_includes_context(self):
        from protean import Domain

        domain = Domain(__name__, "Tests")

        try:
            domain.register(Order)
            domain.register(OrderItem)
            domain.register(Shipment)

            with pytest.raises(IncorrectUsageError) as exc_info:
                domain.init(traverse=False)

            error_msg = str(exc_info.value)
            assert "contents" in error_msg
            assert "Shipment" in error_msg
            assert "OrderItem" in error_msg
            assert "Order" in error_msg
        finally:
            domain.close()
