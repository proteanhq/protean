import pytest

from protean import UnitOfWork
from protean.core.aggregate import BaseAggregate
from protean.fields import Integer, String
from tests.shared import provider_adapter


class Product(BaseAggregate):
    name: String(max_length=100, required=True)
    price: Integer()


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Product)


def test_memory_session_uses_existing_uow_session(test_domain):
    with UnitOfWork():
        product = Product(name="Laptop", price=1000)
        test_domain.repository_for(Product).add(product)

        provider = provider_adapter(test_domain, "default")

        first_session = provider.get_session()

        second_session = provider.get_session()

        assert first_session._db is second_session._db

        schema_name = "product"
        product_data = first_session._db["data"].get(schema_name, {})
        assert len(product_data) == 1
        assert next(iter(product_data.values()))["name"] == "Laptop"

        product_data_2 = second_session._db["data"].get(schema_name, {})
        assert product_data is product_data_2


def test_memory_session_commit_updates_uow_session(test_domain):
    with UnitOfWork() as uow:
        product1 = Product(name="Mouse", price=25)
        test_domain.repository_for(Product).add(product1)

        provider = provider_adapter(test_domain, "default")
        session = provider.get_session()

        schema_name = "product"
        product_id = next(iter(session._db["data"][schema_name].keys()))
        session._db["data"][schema_name][product_id]["price"] = 30

        session.commit()

        uow_session = uow._sessions[provider.name]
        assert uow_session._db["data"][schema_name][product_id]["price"] == 30


def test_memory_session_new_connection_bypasses_uow(test_domain):
    with UnitOfWork():
        product = Product(name="Keyboard", price=50)
        test_domain.repository_for(Product).add(product)

        provider = provider_adapter(test_domain, "default")

        new_conn = provider.get_connection()

        regular_session = provider.get_session()

        assert new_conn._db is not regular_session._db

        schema_name = "product"
        # A new connection copies ``provider._databases``. It holds no rows until the
        # Unit of Work commits.
        assert len(new_conn._db["data"].get(schema_name, {})) == 0
        assert len(regular_session._db["data"].get(schema_name, {})) == 1


def test_create_then_delete_same_aggregate_in_one_uow_persists_nothing(test_domain):
    """The commit skips a deleted record whose schema never reached the live store."""
    with UnitOfWork():
        repo = test_domain.repository_for(Product)
        product = Product(name="Ephemeral", price=1)
        repo.add(product)
        repo._dao.delete(product)

    assert test_domain.repository_for(Product)._dao.query.all().total == 0


def test_memory_session_commit_without_uow(test_domain):
    """The test writes through ``session.write``, as the DAO does.

    ``session.write`` changes the session copy and records the change, and
    ``commit`` merges the recorded change into the live store.
    """
    product = Product(name="Monitor", price=200)
    test_domain.repository_for(Product).add(product)

    provider = provider_adapter(test_domain, "default")
    session = provider.get_session()

    schema_name = "product"
    product_id = next(iter(session._db["data"][schema_name].keys()))
    record = session._db["data"][schema_name][product_id]
    record["price"] = 250
    session.write(schema_name, product_id, record)

    session.commit()

    assert provider._databases[schema_name][product_id]["price"] == 250

    new_session = provider.get_session()
    assert new_session._db["data"][schema_name][product_id]["price"] == 250


def test_memory_session_isolation_with_multiple_providers(test_domain):
    test_domain.config["databases"]["secondary"] = {"provider": "memory"}
    test_domain._initialize()

    with UnitOfWork() as uow:
        product1 = Product(name="Product1", price=100)
        test_domain.repository_for(Product).add(product1)

        # Get sessions through UnitOfWork to ensure they are registered
        default_session = uow.get_session("default")
        secondary_session = uow.get_session("secondary")

        assert default_session._db is not secondary_session._db

        schema_name = "product"
        assert len(default_session._db["data"].get(schema_name, {})) == 1
        assert len(secondary_session._db["data"].get(schema_name, {})) == 0

        assert "default" in uow._sessions
        assert "secondary" in uow._sessions
        assert uow._sessions["default"] is not uow._sessions["secondary"]
