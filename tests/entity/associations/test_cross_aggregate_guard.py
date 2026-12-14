import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.exceptions import IncorrectUsageError
from protean.fields import HasMany, HasOne, Integer, Reference, String


class Order(BaseAggregate):
    name: String(max_length=100)
    items = HasMany("OrderItem")


class OrderItem(BaseEntity):
    sku: String(max_length=50)
    order = Reference(Order)


class Customer(BaseAggregate):
    name: String(max_length=100)
    addresses = HasMany("Address")


class Address(BaseEntity):
    city: String(max_length=100)
    customer = Reference(Customer)


class TestCrossAggregateHasManyGuard:
    @pytest.mark.no_test_domain
    def test_has_many_targeting_foreign_entity_raises(self):
        from protean import Domain

        domain = Domain(__name__, "Tests")

        class Invoice(BaseAggregate):
            total: Integer()
            # OrderItem belongs to Order, so Invoice cannot hold it.
            line_items = HasMany("OrderItem")

        try:
            domain.register(Order)
            domain.register(OrderItem, part_of=Order)
            domain.register(Invoice)

            with pytest.raises(IncorrectUsageError, match="different aggregate"):
                domain.init(traverse=False)
        finally:
            domain.close()

    def test_has_many_within_same_cluster_is_valid(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderItem, part_of=Order)
        test_domain.init(traverse=False)


class TestCrossAggregateHasOneGuard:
    @pytest.mark.no_test_domain
    def test_has_one_targeting_foreign_entity_raises(self):
        from protean import Domain

        domain = Domain(__name__, "Tests")

        class Warehouse(BaseAggregate):
            name: String(max_length=100)
            # Address belongs to Customer, so Warehouse cannot hold it.
            primary_address = HasOne("Address")

        try:
            domain.register(Customer)
            domain.register(Address, part_of=Customer)
            domain.register(Warehouse)

            with pytest.raises(IncorrectUsageError, match="different aggregate"):
                domain.init(traverse=False)
        finally:
            domain.close()

    def test_has_one_within_same_cluster_is_valid(self, test_domain):
        test_domain.register(Customer)
        test_domain.register(Address, part_of=Customer)
        test_domain.init(traverse=False)


class TestCrossAggregateNestedEntityGuard:
    @pytest.mark.no_test_domain
    def test_nested_entity_with_has_one_to_foreign_entity_raises(self):
        from protean import Domain

        domain = Domain(__name__, "Tests")

        class Team(BaseAggregate):
            name: String(max_length=100)
            players = HasMany("Player")

        class Player(BaseEntity):
            name: String(max_length=100)
            # Address belongs to Customer, so Player in the Team cluster cannot hold it.
            home_address = HasOne("Address")
            team = Reference(Team)

        try:
            domain.register(Team)
            domain.register(Player, part_of=Team)
            domain.register(Customer)
            domain.register(Address, part_of=Customer)

            with pytest.raises(IncorrectUsageError, match="different aggregate"):
                domain.init(traverse=False)
        finally:
            domain.close()

    @pytest.mark.no_test_domain
    def test_error_message_includes_context(self):
        from protean import Domain

        domain = Domain(__name__, "Tests")

        class Shipment(BaseAggregate):
            name: String(max_length=100)
            # OrderItem belongs to Order, so Shipment cannot hold it.
            contents = HasMany("OrderItem")

        try:
            domain.register(Order)
            domain.register(OrderItem, part_of=Order)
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
