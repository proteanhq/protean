import pytest
from sqlalchemy.exc import SQLAlchemyError

from tests.shared import provider_adapter

from .elements import Person


@pytest.fixture
def provider(test_domain):
    provider = provider_adapter(test_domain, "default")
    provider._scoped_session_cls.remove()
    yield provider
    provider._scoped_session_cls.remove()


@pytest.mark.sqlite
class TestSqliteGetSession:
    def test_get_session_opens_a_transaction(self, provider):
        assert provider._scoped_session_cls().in_transaction() is False

        session = provider.get_session()

        assert session.is_active is True
        assert session().in_transaction() is True

    def test_a_second_call_keeps_the_open_transaction(self, provider):
        first = provider.get_session()
        transaction = first().get_transaction()
        assert transaction is not None

        second = provider.get_session()

        assert second is first
        assert second().get_transaction() is transaction

    def test_get_connection_after_get_session_uses_the_same_transaction(self, provider):
        transaction = provider.get_session()().get_transaction()

        conn = provider.get_connection()

        assert conn.get_transaction() is transaction

    def test_a_session_whose_flush_failed_is_inactive_until_rolled_back(
        self, provider, test_domain
    ):
        test_domain.register(Person)
        test_domain.init(traverse=False)
        model_cls = test_domain.repository_for(Person)._dao.database_model_cls
        session = provider.new_session()
        session.add(model_cls(id="same", first_name="A", last_name="B", age=1))
        session.add(model_cls(id="same", first_name="C", last_name="D", age=2))

        with pytest.raises(SQLAlchemyError):
            session.flush()
        assert session.is_active is False

        session.rollback()
        assert session.is_active is True
        session.close()
