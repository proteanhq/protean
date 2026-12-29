import threading
from collections.abc import Callable
from typing import Any

import pytest

from protean import Aggregate, UnitOfWork
from protean.exceptions import ExpectedVersionError
from protean.fields import field
from protean.utils.query import Q
from tests.shared import provider_adapter


class Product(Aggregate):
    name: str = field(max_length=100)
    price: int | None = None


class Catalog(Aggregate):
    name: str = field(max_length=100)
    tags: list[str] = field(default_factory=list)
    attributes: dict[str, Any] | list[Any] = field(default_factory=dict)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Product)
    test_domain.register(Catalog)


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


def _in_another_session(test_domain, change: Callable[[], None]) -> None:
    """Run ``change`` on another thread, outside any Unit of Work, and wait for it."""
    errors: list[BaseException] = []

    def run() -> None:
        try:
            with test_domain.domain_context():
                change()
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(timeout=10)
    assert not thread.is_alive()
    assert errors == []


def _stored_product(test_domain, name="Laptop", price=1000) -> str:
    product = Product(name=name, price=price)
    test_domain.repository_for(Product).add(product)
    return product.id


def _change_price(test_domain, product_id: str, price: int) -> None:
    def change() -> None:
        repo = test_domain.repository_for(Product)
        product = repo.get(product_id)
        product.price = price
        repo.add(product)

    _in_another_session(test_domain, change)


def _update_all_in_another_session(test_domain, product_id: str, values) -> None:
    """Change the row with ``update_all``, which leaves ``_version`` as it is."""

    def change() -> None:
        dao = test_domain.repository_for(Product)._dao
        assert dao.update_all(Q(id=product_id), values) == 1

    _in_another_session(test_domain, change)


class TestUpdateAllInAUnitOfWork:
    def test_the_exit_refuses_a_row_another_session_changed(self, test_domain):
        product_id = _stored_product(test_domain)
        dao = test_domain.repository_for(Product)._dao

        with pytest.raises(ExpectedVersionError, match=product_id):
            with UnitOfWork():
                assert dao.update_all(Q(id=product_id), {"name": "Notebook"}) == 1
                _change_price(test_domain, product_id, 1200)

        stored = test_domain.repository_for(Product).get(product_id)
        assert stored.name == "Laptop"
        assert stored.price == 1200

    def test_the_exit_refuses_a_row_whose_version_another_session_kept(
        self, test_domain
    ):
        product_id = _stored_product(test_domain)
        dao = test_domain.repository_for(Product)._dao

        with pytest.raises(ExpectedVersionError, match=product_id):
            with UnitOfWork():
                assert dao.update_all(Q(id=product_id), {"name": "Notebook"}) == 1
                _update_all_in_another_session(test_domain, product_id, {"price": 99})

        stored = test_domain.repository_for(Product).get(product_id)
        assert stored.name == "Laptop"
        assert stored.price == 99

    def test_the_exit_refuses_the_second_of_two_matched_rows(self, test_domain):
        _stored_product(test_domain)
        second_id = _stored_product(test_domain)
        dao = test_domain.repository_for(Product)._dao

        with pytest.raises(ExpectedVersionError, match=second_id):
            with UnitOfWork():
                assert dao.update_all(Q(name="Laptop"), {"price": 1100}) == 2
                _update_all_in_another_session(test_domain, second_id, {"price": 99})

        assert test_domain.repository_for(Product).get(second_id).price == 99

    def test_the_exit_refuses_a_row_another_session_deleted(self, test_domain):
        product_id = _stored_product(test_domain)
        dao = test_domain.repository_for(Product)._dao

        def delete() -> None:
            other_dao = test_domain.repository_for(Product)._dao
            other_dao.delete(other_dao.get(product_id))

        with pytest.raises(ExpectedVersionError, match=product_id):
            with UnitOfWork():
                assert dao.update_all(Q(id=product_id), {"name": "Notebook"}) == 1
                _in_another_session(test_domain, delete)

        assert dao.query.filter(id=product_id).all().total == 0

    def test_an_early_flush_refuses_a_row_another_session_changed(self, test_domain):
        product_id = _stored_product(test_domain)
        dao = test_domain.repository_for(Product)._dao

        uow = UnitOfWork()
        uow.start()
        try:
            assert dao.update_all(Q(id=product_id), {"name": "Notebook"}) == 1
            _change_price(test_domain, product_id, 1200)
            with pytest.raises(ExpectedVersionError, match=product_id):
                dao.flush()
        finally:
            uow.rollback()

        stored = test_domain.repository_for(Product).get(product_id)
        assert stored.name == "Laptop"
        assert stored.price == 1200

    def test_the_exit_commits_when_no_other_session_wrote_the_row(self, test_domain):
        product_id = _stored_product(test_domain)
        dao = test_domain.repository_for(Product)._dao

        with UnitOfWork():
            assert dao.update_all(Q(id=product_id), {"name": "Notebook"}) == 1

        stored = test_domain.repository_for(Product).get(product_id)
        assert stored.name == "Notebook"
        assert stored.price == 1000

    def test_the_exit_commits_a_row_with_list_and_dict_fields(self, test_domain):
        catalog = Catalog(name="Spring", tags=["new"], attributes={"season": "x"})
        test_domain.repository_for(Catalog).add(catalog)
        dao = test_domain.repository_for(Catalog)._dao

        with UnitOfWork():
            assert dao.update_all(Q(id=catalog.id), {"name": "Summer"}) == 1

        stored = test_domain.repository_for(Catalog).get(catalog.id)
        assert stored.name == "Summer"
        assert stored.tags == ["new"]
        assert stored.attributes == {"season": "x"}

    def test_the_exit_commits_a_row_the_unit_of_work_inserted(self, test_domain):
        dao = test_domain.repository_for(Product)._dao

        with UnitOfWork():
            product_id = _stored_product(test_domain)
            assert dao.update_all(Q(id=product_id), {"name": "Notebook"}) == 1

        stored = test_domain.repository_for(Product).get(product_id)
        assert stored.name == "Notebook"

    def test_the_exit_commits_a_row_the_unit_of_work_saved_first(self, test_domain):
        product_id = _stored_product(test_domain)
        repo = test_domain.repository_for(Product)

        with UnitOfWork():
            product = repo.get(product_id)
            product.price = 1100
            repo.add(product)
            assert repo._dao.update_all(Q(id=product_id), {"name": "Notebook"}) == 1

        stored = repo.get(product_id)
        assert stored.name == "Notebook"
        assert stored.price == 1100

    def test_the_exit_refuses_a_row_saved_first_that_another_session_changed(
        self, test_domain
    ):
        product_id = _stored_product(test_domain)
        repo = test_domain.repository_for(Product)

        with pytest.raises(ExpectedVersionError, match=product_id):
            with UnitOfWork():
                product = repo.get(product_id)
                product.price = 1100
                repo.add(product)
                assert repo._dao.update_all(Q(id=product_id), {"name": "Notebook"}) == 1
                _update_all_in_another_session(
                    test_domain, product_id, {"name": "Netbook"}
                )

        stored = repo.get(product_id)
        assert stored.name == "Netbook"
        assert stored.price == 1000

    def test_the_first_recorded_row_wins_over_a_second_update_all(self, test_domain):
        product_id = _stored_product(test_domain)
        dao = test_domain.repository_for(Product)._dao

        with pytest.raises(ExpectedVersionError, match=product_id):
            with UnitOfWork():
                assert dao.update_all(Q(id=product_id), {"name": "Notebook"}) == 1
                _change_price(test_domain, product_id, 1200)
                assert dao.update_all(Q(id=product_id), {"name": "Netbook"}) == 1

        stored = test_domain.repository_for(Product).get(product_id)
        assert stored.name == "Laptop"
        assert stored.price == 1200

    def test_a_second_update_all_checks_the_original_row(self, test_domain):
        product_id = _stored_product(test_domain)
        dao = test_domain.repository_for(Product)._dao

        # After the other session's change, the live row equals this session's
        # copy, so only a check against the original row refuses the exit.
        with pytest.raises(ExpectedVersionError, match=product_id):
            with UnitOfWork():
                assert dao.update_all(Q(id=product_id), {"name": "Notebook"}) == 1
                _update_all_in_another_session(
                    test_domain, product_id, {"name": "Notebook"}
                )
                assert dao.update_all(Q(id=product_id), {"price": 1}) == 1

        stored = test_domain.repository_for(Product).get(product_id)
        assert stored.name == "Notebook"
        assert stored.price == 1000

    def test_the_commit_refuses_a_row_changed_after_the_flush(self, test_domain):
        product_id = _stored_product(test_domain)
        dao = test_domain.repository_for(Product)._dao
        provider = provider_adapter(test_domain, "default")
        session = provider.get_session()

        assert (
            dao._adapter.update_all(session, Q(id=product_id), {"name": "Notebook"})
            == 1
        )
        provider.flush(session)
        # The flush holds the lock, which this thread can take again.
        assert dao.update_all(Q(id=product_id), {"price": 99}) == 1

        with pytest.raises(ExpectedVersionError, match=product_id):
            provider.commit(session)

        stored = test_domain.repository_for(Product).get(product_id)
        assert stored.name == "Laptop"
        assert stored.price == 99

    def test_a_second_update_all_after_a_commit_commits(self, test_domain):
        product_id = _stored_product(test_domain)
        dao = test_domain.repository_for(Product)._dao
        provider = provider_adapter(test_domain, "default")
        session = provider.get_session()

        assert (
            dao._adapter.update_all(session, Q(id=product_id), {"name": "Notebook"})
            == 1
        )
        session.commit()
        assert dao._adapter.update_all(session, Q(id=product_id), {"price": 1}) == 1
        session.commit()

        stored = test_domain.repository_for(Product).get(product_id)
        assert stored.name == "Notebook"
        assert stored.price == 1

    def test_the_flush_refuses_and_releases_the_lock(self, test_domain):
        product_id = _stored_product(test_domain)
        dao = test_domain.repository_for(Product)._dao
        provider = provider_adapter(test_domain, "default")
        session = provider.get_session()

        assert (
            dao._adapter.update_all(session, Q(id=product_id), {"name": "Notebook"})
            == 1
        )
        _change_price(test_domain, product_id, 1200)

        with pytest.raises(ExpectedVersionError, match=product_id):
            provider.flush(session)

        # Another thread can take the lock, so the flush released it.
        _change_price(test_domain, product_id, 1300)
        assert test_domain.repository_for(Product).get(product_id).price == 1300

    def test_a_rollback_clears_the_row_checks(self, test_domain):
        product_id = _stored_product(test_domain)
        dao = test_domain.repository_for(Product)._dao
        provider = provider_adapter(test_domain, "default")
        session = provider.get_session()

        assert (
            dao._adapter.update_all(session, Q(id=product_id), {"name": "Notebook"})
            == 1
        )
        _change_price(test_domain, product_id, 1200)
        session.rollback()

        session.commit()
        stored = test_domain.repository_for(Product).get(product_id)
        assert stored.name == "Laptop"
        assert stored.price == 1200


class TestSaveAfterAClaim:
    """A save checks the version the row had before the Unit of Work claimed it."""

    @staticmethod
    def _claim_and_save(test_domain, product_id: str) -> None:
        repo = test_domain.repository_for(Product)
        (product,) = repo._dao.claim(Q(id=product_id), {"name": "Claimed"}, limit=1)
        product.price = 1500
        repo.add(product)

    def test_the_exit_commits_the_claim_and_the_save(self, test_domain):
        product_id = _stored_product(test_domain)
        repo = test_domain.repository_for(Product)
        version = repo.get(product_id)._version

        with UnitOfWork():
            self._claim_and_save(test_domain, product_id)

        stored = repo.get(product_id)
        assert (stored.name, stored.price) == ("Claimed", 1500)
        assert stored._version == version + 2

    def test_the_exit_refuses_a_row_another_session_changed(self, test_domain):
        product_id = _stored_product(test_domain)

        with pytest.raises(ExpectedVersionError), UnitOfWork():
            self._claim_and_save(test_domain, product_id)
            _change_price(test_domain, product_id, 1200)

        stored = test_domain.repository_for(Product).get(product_id)
        assert (stored.name, stored.price) == ("Laptop", 1200)
