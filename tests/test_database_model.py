import pytest

from protean import Aggregate, DatabaseModel
from protean.exceptions import IncorrectUsageError, NotSupportedError
from protean.utils import _fully_qualified_name


class Person(Aggregate):
    name: str | None = None


class PersonModel(DatabaseModel):
    name: str | None = None


class AssociatedPersonModel(DatabaseModel, part_of=Person):
    name: str | None = None


class Order(Aggregate):
    name: str | None = None
    amount: int | None = None


class OrderModel(DatabaseModel, part_of=Order):
    name: str | None = None


class OrderWithNameOnly(Aggregate):
    name: str | None = None


class OrderModelWithExtraField(DatabaseModel, part_of=OrderWithNameOnly):
    name: str | None = None
    bogus: str | None = None


class TestDatabaseModelInitialization:
    def test_base_database_model_cannot_be_instantiated(self):
        with pytest.raises(NotSupportedError) as exception:
            DatabaseModel()
        assert str(exception.value) == "BaseDatabaseModel cannot be instantiated"

    def test_database_model_should_be_associated_with_an_aggregate_or_entity(
        self, test_domain
    ):
        test_domain.register(Person)

        with pytest.raises(IncorrectUsageError) as exception:
            test_domain.register(PersonModel)
        assert (
            str(exception.value)
            == "Database Model `PersonModel` should be associated with an "
            "Aggregate, an Entity or a Projection"
        )

    def test_database_model_can_be_registered_with_domain(self, test_domain):
        test_domain.register(Person)
        test_domain.register(AssociatedPersonModel)

        assert (
            _fully_qualified_name(AssociatedPersonModel)
            in test_domain.registry.database_models
        )

    def test_database_model_with_subset_of_fields_is_valid(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderModel)

        assert _fully_qualified_name(OrderModel) in test_domain.registry.database_models

    def test_database_model_with_extra_fields_raises_error(self, test_domain):
        test_domain.register(OrderWithNameOnly)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(OrderModelWithExtraField)

        assert "bogus" in str(exc.value)
        assert "Order" in str(exc.value)
