"""A projection stored in a cache takes no database model.

A class target raises at registration when the projection is already
registered with a cache, and otherwise at ``domain.init()``. A string target
raises at ``domain.init()``, when the name resolves.
"""

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.database_model import BaseDatabaseModel
from protean.core.projection import BaseProjection
from protean.exceptions import IncorrectUsageError
from protean.fields import Identifier, String, Text
from protean.utils import fqn


class Order(BaseAggregate):
    name = String()


class OrderCard(BaseProjection):
    order_id = Identifier(identifier=True)
    status = String()


class OrderCardModel(BaseDatabaseModel):
    status = Text()


class OrderModel(BaseDatabaseModel):
    name = Text()


EXPECTED_MESSAGE = (
    "Projection `OrderCard` is stored in cache `default`, so it has no "
    "database model. Remove `OrderCardModel` or store the projection in a "
    "database."
)


@pytest.fixture
def cached_projection(test_domain):
    test_domain.config["caches"] = {"default": {"provider": "memory"}}
    test_domain.register(OrderCard, cache="default")


@pytest.mark.usefixtures("cached_projection")
class TestCacheBackedProjectionRefusesModel:
    def test_decorator_with_class_target_raises(self, test_domain):
        with pytest.raises(IncorrectUsageError) as exc:

            @test_domain.database_model(part_of=OrderCard, schema_name="cards")
            class OrderCardModel:
                status = Text()

        assert str(exc.value) == EXPECTED_MESSAGE
        assert test_domain._database_models[fqn(OrderCard)] == {}

    def test_register_with_class_target_raises(self, test_domain):
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(OrderCardModel, part_of=OrderCard)

        assert str(exc.value) == EXPECTED_MESSAGE
        assert exc.value.location == "Domain.database_model"
        assert test_domain._database_models[fqn(OrderCard)] == {}

    def test_cache_refusal_comes_before_the_field_check(self, test_domain):
        with pytest.raises(IncorrectUsageError) as exc:

            @test_domain.database_model(part_of=OrderCard)
            class OrderCardModel:
                nonexistent = Text()

        assert str(exc.value) == EXPECTED_MESSAGE

    def test_string_target_raises_at_init(self, test_domain):
        test_domain.register(OrderCardModel, part_of="OrderCard")

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert str(exc.value) == EXPECTED_MESSAGE
        assert exc.value.location == "Domain.init"
        assert test_domain._database_models[fqn(OrderCard)] == {}


class TestModelFiledBeforeTheProjectionTakesACache:
    @pytest.fixture(autouse=True)
    def cache_config(self, test_domain):
        test_domain.config["caches"] = {"default": {"provider": "memory"}}

    def test_projection_registered_with_cache_after_model_raises_at_init(
        self, test_domain
    ):
        class Card(BaseProjection):
            card_id = Identifier(identifier=True)
            status = String()

        class CardModel(BaseDatabaseModel):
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
        class Card(BaseProjection):
            card_id = Identifier(identifier=True)
            status = String()

        class CardModel(BaseDatabaseModel):
            status = Text()

        test_domain.register(Card)
        test_domain.register(CardModel, part_of=Card)
        test_domain.register(Card, cache="default")

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Remove `CardModel`" in str(exc.value)


class TestDatabaseBackedTargetsKeepTheirModel:
    def test_projection_without_cache_files_class_target_model(self, test_domain):
        test_domain.register(OrderCard)
        test_domain.register(OrderCardModel, part_of=OrderCard)
        test_domain.init(traverse=False)

        assert test_domain._database_models[fqn(OrderCard)][None] is OrderCardModel

    def test_projection_without_cache_files_string_target_model(self, test_domain):
        test_domain.register(OrderCard)
        test_domain.register(OrderCardModel, part_of="OrderCard")
        test_domain.init(traverse=False)

        assert test_domain._database_models[fqn(OrderCard)][None] is OrderCardModel

    def test_aggregate_model_is_filed(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderModel, part_of=Order)
        test_domain.init(traverse=False)

        assert test_domain._database_models[fqn(Order)][None] is OrderModel
