import pytest

from protean import Aggregate, DatabaseModel, Projection
from protean.exceptions import IncorrectUsageError
from protean.fields import Identifier, String, Text
from protean.utils import fqn


class Order(Aggregate):
    name = String()


class OrderModel(DatabaseModel, part_of=Order):
    name = Text()


class OrderCard(Projection, cache="default"):
    order_id = Identifier(identifier=True)
    status = String()


class OrderCardModel(DatabaseModel, part_of=OrderCard):
    status = Text()


class OrderCardModelWithSchemaName(
    DatabaseModel, part_of=OrderCard, schema_name="cards"
):
    status = Text()


class OrderCardModelWithUnknownField(DatabaseModel, part_of=OrderCard):
    nonexistent = Text()


class OrderCardModelWithStringTarget(DatabaseModel, part_of="OrderCard"):
    status = Text()


class StoredOrderCard(Projection):
    order_id = Identifier(identifier=True)
    status = String()


class StoredOrderCardModel(DatabaseModel, part_of=StoredOrderCard):
    status = Text()


class StoredOrderCardModelWithStringTarget(DatabaseModel, part_of="StoredOrderCard"):
    status = Text()


def expected_message(model_name: str) -> str:
    return (
        "Projection `OrderCard` is stored in cache `default`, so it has no "
        f"database model. Remove `{model_name}` or store the projection in a "
        "database."
    )


@pytest.fixture
def cached_projection(test_domain):
    test_domain.config["caches"] = {"default": {"provider": "memory"}}
    test_domain.register(OrderCard)


@pytest.mark.usefixtures("cached_projection")
class TestCacheBackedProjectionRefusesModel:
    def test_decorator_with_class_target_raises(self, test_domain):
        """A model whose class keywords name a cached projection raises at register()."""
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(OrderCardModelWithSchemaName)

        assert str(exc.value) == expected_message("OrderCardModelWithSchemaName")
        assert test_domain._database_models[fqn(OrderCard)] == {}

    def test_register_with_class_target_raises(self, test_domain):
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(OrderCardModel)

        assert str(exc.value) == expected_message("OrderCardModel")
        assert exc.value.location == "Domain.database_model"
        assert test_domain._database_models[fqn(OrderCard)] == {}

    def test_cache_refusal_comes_before_the_field_check(self, test_domain):
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(OrderCardModelWithUnknownField)

        assert str(exc.value) == expected_message("OrderCardModelWithUnknownField")

    def test_string_target_raises_at_init(self, test_domain):
        test_domain.register(OrderCardModelWithStringTarget)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert str(exc.value) == expected_message("OrderCardModelWithStringTarget")
        assert exc.value.location == "Domain.init"
        assert test_domain._database_models[fqn(OrderCard)] == {}


class TestModelFiledBeforeTheProjectionTakesACache:
    @pytest.fixture(autouse=True)
    def cache_config(self, test_domain):
        test_domain.config["caches"] = {"default": {"provider": "memory"}}

    def test_projection_registered_with_cache_after_model_raises_at_init(
        self, test_domain
    ):
        class Card(Projection):
            card_id = Identifier(identifier=True)
            status = String()

        class CardModel(DatabaseModel):
            status = Text()

        test_domain.register(CardModel, part_of=Card)
        test_domain.register(Card, cache="default")

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert str(exc.value) == (
            "Projection `Card` is stored in cache `default`, so it has no "
            "database model. Remove `CardModel` or store the projection in a "
            "database."
        )
        assert exc.value.location == "Domain.init"

    def test_projection_reregistered_with_cache_after_model_raises_at_init(
        self, test_domain
    ):
        class Card(Projection):
            card_id = Identifier(identifier=True)
            status = String()

        class CardModel(DatabaseModel):
            status = Text()

        test_domain.register(Card)
        test_domain.register(CardModel, part_of=Card)
        test_domain.register(Card, cache="default")

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Remove `CardModel`" in str(exc.value)


class TestDatabaseBackedTargetsKeepTheirModel:
    def test_projection_without_cache_files_class_target_model(self, test_domain):
        test_domain.register(StoredOrderCard)
        test_domain.register(StoredOrderCardModel)
        test_domain.init(traverse=False)

        assert (
            test_domain._database_models[fqn(StoredOrderCard)][None]
            is StoredOrderCardModel
        )

    def test_projection_without_cache_files_string_target_model(self, test_domain):
        test_domain.register(StoredOrderCard)
        test_domain.register(StoredOrderCardModelWithStringTarget)
        test_domain.init(traverse=False)

        assert (
            test_domain._database_models[fqn(StoredOrderCard)][None]
            is StoredOrderCardModelWithStringTarget
        )

    def test_aggregate_model_is_filed(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderModel)
        test_domain.init(traverse=False)

        assert test_domain._database_models[fqn(Order)][None] is OrderModel
