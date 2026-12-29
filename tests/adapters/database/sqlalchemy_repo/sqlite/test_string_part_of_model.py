import pytest
from sqlalchemy import inspect

from protean import Aggregate, DatabaseModel
from protean.domain import Domain
from protean.fields import field
from tests.shared import provider_adapter


class OrderModel(DatabaseModel, part_of="Order", schema_name="custom_orders"):
    pass


class Order(Aggregate):
    name: str | None = field(max_length=50, default=None)


@pytest.fixture
def domain():
    domain = Domain(
        name="StringPartOfModel",
        config={
            "databases": {
                "default": {"provider": "sqlite", "database_uri": "sqlite:///:memory:"}
            }
        },
    )
    yield domain
    domain.close()


@pytest.mark.sqlite
@pytest.mark.no_test_domain
def test_an_aggregate_round_trips_through_a_string_part_of_model(domain):
    # The model registers before the aggregate its string ``part_of`` names.
    domain.register(OrderModel)
    domain.register(Order)
    domain.init(traverse=False)

    with domain.domain_context():
        repo = domain.repository_for(Order)
        provider = provider_adapter(domain, "default")
        dao = repo._dao
        provider._metadata.create_all(provider._engine)

        saved = Order(name="Widget")
        repo.add(saved)
        loaded = repo.get(saved.id)
        tables = inspect(provider._engine).get_table_names()

    assert OrderModel.meta_.part_of is Order
    assert dao.database_model_cls.__tablename__ == "custom_orders"
    assert "custom_orders" in tables
    assert loaded.id == saved.id
    assert loaded.name == "Widget"
