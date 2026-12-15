import pytest

from protean import Aggregate, DatabaseModel
from protean.exceptions import IncorrectUsageError
from protean.fields import Integer, String, Text
from protean.utils import _fully_qualified_name
from tests.adapters.database_model.dict_model.elements import (
    Provider,
    ProviderCustomModel,
)


@pytest.mark.database
class TestSchemaNameDerivation:
    def test_that_explicit_schema_name_is_used_if_provided(self, test_domain):
        test_domain.register(Provider)
        test_domain.register(
            ProviderCustomModel, part_of=Provider, schema_name="adults"
        )

        assert ProviderCustomModel.derive_schema_name() == "adults"

    def test_that_schema_name_is_derived_from_entity_name_if_not_provided(
        self, test_domain
    ):
        test_domain.register(Provider)
        test_domain.register(ProviderCustomModel, part_of=Provider)

        assert ProviderCustomModel.derive_schema_name() == "provider"

    def test_that_schema_name_on_the_database_model_sets_the_table_name(
        self, test_domain
    ):
        class Order(BaseAggregate):
            name = String(max_length=100)

        test_domain.register(Order)

        @test_domain.database_model(part_of=Order, schema_name="orders")
        class OrderModel(BaseDatabaseModel):
            name = Text()

        test_domain.init(traverse=False)

        assert OrderModel.derive_schema_name() == "orders"

    def test_same_model_is_returned_once_generated(self, test_domain):
        test_domain.register(Provider)
        test_domain.register(ProviderCustomModel, part_of=Provider)

        model1 = test_domain.repository_for(Provider)._database_model
        model2 = test_domain.repository_for(Provider)._database_model
        assert model1 is model2


@pytest.mark.database
class TestModelCacheByFQN:
    def test_same_class_name_different_modules_get_distinct_models(self, test_domain):
        class Item(Aggregate):
            name = String(max_length=50)

        # The nesting gives the second Item another qualname, as a second module
        # would. The two aggregates then get different fully qualified names.
        class ItemNamespace:
            class Item(Aggregate):
                code = Integer()

        test_domain.register(Item)
        test_domain.register(ItemNamespace.Item)

        model1 = test_domain.repository_for(Item)._database_model
        model2 = test_domain.repository_for(ItemNamespace.Item)._database_model

        assert model1 is not model2
        assert model1.meta_.part_of is Item
        assert model2.meta_.part_of is ItemNamespace.Item


@pytest.mark.database
class TestMultipleModelsPerAggregate:
    def test_two_models_for_same_aggregate_different_databases(self, test_domain):
        class Order(Aggregate):
            name = String(max_length=100)

        class OrderMemoryModel(DatabaseModel, part_of=Order, database_type="memory"):
            name = Text()

        class OrderOtherModel(DatabaseModel, part_of=Order, database_type="postgresql"):
            name = Text()

        test_domain.register(Order)
        test_domain.register(OrderMemoryModel)
        test_domain.register(OrderOtherModel)

        entity_key = _fully_qualified_name(Order)
        assert "memory" in test_domain._database_models[entity_key]
        assert "postgresql" in test_domain._database_models[entity_key]
        assert test_domain._database_models[entity_key]["memory"] is OrderMemoryModel
        assert test_domain._database_models[entity_key]["postgresql"] is OrderOtherModel

    def test_type_specific_model_is_resolved_over_generic(self, test_domain):
        class Product(Aggregate):
            name = String(max_length=100)

        class ProductGenericModel(DatabaseModel, part_of=Product):
            name = Text()

        class ProductMemoryModel(
            DatabaseModel,
            part_of=Product,
            database_type="memory",
        ):
            name = Text()

        test_domain.register(Product)
        test_domain.register(ProductGenericModel)
        test_domain.register(ProductMemoryModel)
        test_domain.init(traverse=False)

        repo = test_domain.repository_for(Product)
        # The default test provider is memory, so the provider picks the
        # memory-specific model.
        model = repo._database_model
        assert model.meta_.part_of is Product

    def test_generic_model_used_as_fallback(self, test_domain):
        class Widget(Aggregate):
            name = String(max_length=100)

        class WidgetGenericModel(DatabaseModel, part_of=Widget):
            name = Text()

        test_domain.register(Widget)
        test_domain.register(WidgetGenericModel)
        test_domain.init(traverse=False)

        repo = test_domain.repository_for(Widget)
        model = repo._database_model
        assert model.meta_.part_of is Widget

    def test_nonmatching_model_falls_back_to_auto_construction(self, test_domain):
        class Gadget(Aggregate):
            name = String(max_length=100)

        class GadgetPostgresModel(
            DatabaseModel,
            part_of=Gadget,
            database_type="postgresql",
        ):
            name = Text()

        test_domain.register(Gadget)
        test_domain.register(GadgetPostgresModel)
        test_domain.init(traverse=False)

        # The default test provider is memory. Gadget has no memory model and no
        # generic model.
        repo = test_domain.repository_for(Gadget)
        model = repo._database_model
        assert model is not GadgetPostgresModel
        assert model.meta_.part_of is Gadget

    def test_duplicate_model_for_same_database_raises_error(self, test_domain):
        class Invoice(Aggregate):
            name = String(max_length=100)

        class InvoiceModel1(DatabaseModel, part_of=Invoice, database_type="memory"):
            name = Text()

        class InvoiceModel2(DatabaseModel, part_of=Invoice, database_type="memory"):
            name = Text()

        test_domain.register(Invoice)
        test_domain.register(InvoiceModel1)

        with pytest.raises(IncorrectUsageError, match="already registered"):
            test_domain.register(InvoiceModel2)
