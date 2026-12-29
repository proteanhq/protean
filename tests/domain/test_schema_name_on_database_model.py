"""The table name is set only on a database model (ADR-0050, decision 10)."""

import pytest

from protean import Aggregate, DatabaseModel, Entity, Projection
from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.core.projection import BaseProjection
from protean.domain import Domain
from protean.exceptions import ConfigurationError
from protean.fields import auto, field


def _assert_moved(
    exc: pytest.ExceptionInfo[ConfigurationError], element_name: str
) -> None:
    message = str(exc.value)
    assert "schema_name" in message
    assert f"@domain.database_model(part_of={element_name})" in message


class TestSchemaNameRefusedThroughTheDecorator:
    def test_aggregate(self, test_domain):
        with pytest.raises(ConfigurationError) as exc:

            @test_domain.aggregate(schema_name="orders")
            class Order(BaseAggregate):
                name: str | None = field(max_length=50, default=None)

        _assert_moved(exc, "Order")

    def test_entity(self, test_domain):
        @test_domain.aggregate
        class Order(BaseAggregate):
            name: str | None = field(max_length=50, default=None)

        with pytest.raises(ConfigurationError) as exc:

            @test_domain.entity(part_of=Order, schema_name="order_items")
            class OrderItem(BaseEntity):
                sku: str | None = field(max_length=50, default=None)

        _assert_moved(exc, "OrderItem")

    def test_projection(self, test_domain):
        with pytest.raises(ConfigurationError) as exc:

            @test_domain.projection(schema_name="summaries")
            class Summary(BaseProjection):
                id: str = auto(identifier=True)

        _assert_moved(exc, "Summary")


class TestSchemaNameRefusedThroughRegister:
    def test_aggregate(self, test_domain):
        class Order(Aggregate):
            name: str | None = field(max_length=50, default=None)

        with pytest.raises(ConfigurationError) as exc:
            test_domain.register(Order, schema_name="orders")

        _assert_moved(exc, "Order")

    def test_entity(self, test_domain):
        class Order(Aggregate):
            name: str | None = field(max_length=50, default=None)

        class OrderItem(Entity):
            sku: str | None = field(max_length=50, default=None)

        test_domain.register(Order)
        with pytest.raises(ConfigurationError) as exc:
            test_domain.register(OrderItem, part_of=Order, schema_name="order_items")

        _assert_moved(exc, "OrderItem")

    def test_projection(self, test_domain):
        class Summary(Projection):
            id: str = auto(identifier=True)

        with pytest.raises(ConfigurationError) as exc:
            test_domain.register(Summary, schema_name="summaries")

        _assert_moved(exc, "Summary")


class TestSchemaNameRefusedAsAClassKeyword:
    @pytest.mark.parametrize("base", [Aggregate, Projection])
    def test_class_keyword(self, base):
        with pytest.raises(ConfigurationError) as exc:

            class Summary(base, schema_name="summaries"):
                id: str = auto(identifier=True)

        _assert_moved(exc, "Summary")
        # The moved check runs before the generic framework-set check.
        assert "Moved option(s) on `Summary`" in str(exc.value)

    def test_class_keyword_on_entity(self, test_domain):
        class Order(Aggregate):
            name: str | None = field(max_length=50, default=None)

        test_domain.register(Order)

        with pytest.raises(ConfigurationError) as exc:

            class OrderItem(Entity, part_of=Order, schema_name="order_items"):
                sku: str | None = field(max_length=50, default=None)

        _assert_moved(exc, "OrderItem")


class TestDerivedSchemaName:
    def test_aggregate_derives_the_snake_cased_class_name(self, test_domain):
        class OrderLine(Aggregate):
            name: str | None = field(max_length=50, default=None)

        test_domain.register(OrderLine)

        assert OrderLine.meta_.schema_name == "order_line"

    def test_database_model_sets_the_table_name(self, test_domain):
        class Order(Aggregate):
            name: str | None = field(max_length=50, default=None)

        test_domain.register(Order)

        class OrderModel(DatabaseModel, part_of=Order, schema_name="orders"):
            pass

        test_domain.register(OrderModel)

        test_domain.init(traverse=False)

        assert OrderModel.derive_schema_name() == "orders"
        assert Order.meta_.schema_name == "order"


class TestFrameworkClonesKeepTheirTableNames:
    @pytest.mark.no_test_domain
    def test_default_provider(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)

        with domain.domain_context():
            outbox_repo = domain._get_outbox_repo("default")
            marker_repo = domain._infrastructure.get_processed_message_repo("default")

            assert outbox_repo.meta_.part_of.meta_.schema_name == "outbox"
            assert marker_repo.meta_.part_of.meta_.schema_name == "processed_message"

    @pytest.mark.no_test_domain
    def test_two_managed_providers(self):
        domain = Domain(name="Test")
        domain.config["databases"]["secondary"] = {
            "provider": "memory",
            "managed": True,
        }
        domain.init(traverse=False)

        with domain.domain_context():
            for provider in ("default", "secondary"):
                outbox_cls = domain._get_outbox_repo(provider).meta_.part_of
                marker_cls = domain._infrastructure.get_processed_message_repo(
                    provider
                ).meta_.part_of

                # Each provider's clone has its own class name.
                assert provider.capitalize() in outbox_cls.__name__
                assert outbox_cls.meta_.schema_name == "outbox"
                assert marker_cls.meta_.schema_name == "processed_message"


class TestMemoryProviderStoresUnderTheModelTableName:
    @pytest.mark.no_test_domain
    def test_rows_land_under_the_model_schema_name(self):
        domain = Domain(name="Test")

        class Order(Aggregate):
            name: str | None = field(max_length=50, default=None)

        domain.register(Order)

        class OrderModel(DatabaseModel, part_of=Order, schema_name="orders"):
            pass

        domain.register(OrderModel)

        domain.init(traverse=False)

        with domain.domain_context():
            order = Order(name="first")
            domain.repository_for(Order).add(order)

            dao = domain.repository_for(Order)._dao
            assert dao.schema_name == "orders"
            assert list(dao.provider._adapter._databases["orders"]) == [str(order.id)]
            assert "order" not in dao.provider._adapter._databases
