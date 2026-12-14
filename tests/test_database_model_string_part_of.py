import pytest

from protean import Aggregate, DatabaseModel, Entity, Projection
from protean.exceptions import ConfigurationError, IncorrectUsageError
from protean.fields import HasMany, Identifier, String, Text
from protean.ir.diagnostics import DiagnosticCode
from protean.utils import fqn


class Order(Aggregate):
    name = String()
    items = HasMany("LineItem")


class LineItem(Entity, part_of="Order"):
    sku = String()


class OrderSummary(Projection):
    order_id = Identifier(identifier=True)
    name = String()


class OrderModelWithStringTarget(DatabaseModel, part_of="Order"):
    name = Text()


class OrderModelWithClassTarget(DatabaseModel, part_of=Order):
    name = Text()


class OrderSummaryModel(DatabaseModel, part_of="OrderSummary"):
    name = Text()


class OrderModel(DatabaseModel, part_of="Ordr"):
    name = Text()


class SqliteOrderModelWithClassTarget(
    DatabaseModel, part_of=Order, database_type="sqlite"
):
    name = Text()


class SqliteOrderModelWithStringTarget(
    DatabaseModel, part_of="Order", database_type="sqlite"
):
    name = Text()


class OtherOrderModel(DatabaseModel, part_of="Order"):
    name = Text()


class SqliteOtherOrderModel(DatabaseModel, part_of="Order", database_type="sqlite"):
    name = Text()


class PostgresqlOtherOrderModel(
    DatabaseModel, part_of="Order", database_type="postgresql"
):
    name = Text()


class BogusOrderModel(DatabaseModel, part_of="Order"):
    name = Text()
    bogus = Text()


class BogusOrderModelWithClassTarget(DatabaseModel, part_of=Order):
    name = Text()
    bogus = Text()


class ItemModel(DatabaseModel, part_of="LineItem"):
    sku = Text()


class TestStringTargetResolves:
    def test_model_registered_before_its_aggregate_resolves_at_init(self, test_domain):
        test_domain.register(OrderModelWithStringTarget)
        test_domain.register(Order)
        test_domain.register(LineItem)
        test_domain.init(traverse=False)

        assert OrderModelWithStringTarget.meta_.part_of is Order
        assert (
            test_domain._database_models[fqn(Order)][None] is OrderModelWithStringTarget
        )

    def test_string_naming_a_projection_files_the_model_under_it(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(OrderSummaryModel)
        test_domain.init(traverse=False)

        assert OrderSummaryModel.meta_.part_of is OrderSummary
        assert (
            test_domain._database_models[fqn(OrderSummary)][None] is OrderSummaryModel
        )

    def test_string_naming_an_entity_with_a_string_part_of(self, test_domain):
        test_domain.register(ItemModel)
        test_domain.register(LineItem)
        test_domain.register(Order)
        test_domain.init(traverse=False)

        assert ItemModel.meta_.part_of is LineItem
        assert test_domain._database_models[fqn(LineItem)][None] is ItemModel

    def test_a_string_model_is_not_filed_before_init(self, test_domain):
        test_domain.register(Order)
        test_domain.register(LineItem)
        test_domain.register(OrderModelWithStringTarget)

        assert None not in test_domain._database_models[fqn(Order)]

    def test_a_second_init_does_not_file_the_model_again(self, test_domain):
        test_domain.register(Order)
        test_domain.register(LineItem)
        test_domain.register(OrderModelWithStringTarget)
        test_domain.init(traverse=False)
        test_domain.init(traverse=False)

        assert test_domain._database_models[fqn(Order)] == {
            None: OrderModelWithStringTarget
        }


class TestStringTargetErrors:
    def test_an_unknown_name_fails_init_naming_model_and_target(self, test_domain):
        test_domain.register(Order)
        test_domain.register(LineItem)
        test_domain.register(OrderModel)

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        assert "`OrderModel` references `Ordr` via part_of" in str(exc.value)
        assert "Ordr" not in test_domain._database_models

    def test_an_extra_field_fails_at_init_with_the_class_form_message(
        self, test_domain
    ):
        # The target is not known yet, so registration succeeds.
        test_domain.register(BogusOrderModel)
        test_domain.register(Order)
        test_domain.register(LineItem)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert str(exc.value) == (
            "Database Model `BogusOrderModel` has field(s) {'bogus'} "
            "not declared in `Order`"
        )

    def test_two_string_models_for_one_target_and_database_fail_init(self, test_domain):
        test_domain.register(Order)
        test_domain.register(LineItem)
        test_domain.register(OrderModelWithStringTarget)
        test_domain.register(OtherOrderModel)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert exc.value.code == DiagnosticCode.USAGE_DUPLICATE_DATABASE_MODEL
        assert str(exc.value) == (
            "A database model for `Order` targeting database `None` "
            "is already registered"
        )

    def test_a_class_model_and_a_string_model_for_one_target_fail_init(
        self, test_domain
    ):
        test_domain.register(Order)
        test_domain.register(LineItem)
        test_domain.register(SqliteOrderModelWithClassTarget)
        test_domain.register(SqliteOtherOrderModel)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert exc.value.code == DiagnosticCode.USAGE_DUPLICATE_DATABASE_MODEL

    def test_string_models_for_different_databases_both_file(self, test_domain):
        test_domain.register(Order)
        test_domain.register(LineItem)
        test_domain.register(SqliteOrderModelWithStringTarget)
        test_domain.register(PostgresqlOtherOrderModel)
        test_domain.init(traverse=False)

        assert test_domain._database_models[fqn(Order)] == {
            "sqlite": SqliteOrderModelWithStringTarget,
            "postgresql": PostgresqlOtherOrderModel,
        }


class TestClassTargetIsUnchanged:
    def test_an_extra_field_still_fails_at_registration(self, test_domain):
        test_domain.register(Order)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(BogusOrderModelWithClassTarget)

        assert "bogus" in str(exc.value)

    def test_a_class_model_is_filed_at_registration(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderModelWithClassTarget)

        assert (
            test_domain._database_models[fqn(Order)][None] is OrderModelWithClassTarget
        )
