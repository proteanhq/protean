import logging
from unittest.mock import PropertyMock, patch

import pytest

from protean.core.aggregate import BaseAggregate
from protean.exceptions import NotSupportedError
from protean.fields import Integer, String
from protean.port.database import BaseDatabase, DatabaseCapabilities, DatabasePort
from tests.shared import provider_adapter


class Widget(BaseAggregate):
    name: String(max_length=100, required=True)
    weight: Integer(default=0)


class TestRawQueryCapabilityGating:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Widget)
        test_domain.init(traverse=False)

    def test_provider_raw_succeeds_when_capable(self, test_domain):
        provider = provider_adapter(test_domain, "default")
        if DatabaseCapabilities.RAW_QUERIES not in provider.capabilities:
            return

        if provider.__class__.__name__ == "MemoryDatabase":
            result = provider.raw('{"name":"nonexistent"}')
            assert isinstance(result, list)
        else:
            result = provider.raw("SELECT 1")
            assert result is not None

    def test_provider_raw_raises_when_not_capable(self, test_domain):
        provider = test_domain.databases["default"]
        if DatabaseCapabilities.RAW_QUERIES in provider.capabilities:
            return

        with pytest.raises(NotSupportedError, match="does not support raw queries"):
            provider.raw("SELECT 1")

    def test_queryset_raw_raises_when_not_capable(self, test_domain):
        provider = test_domain.databases["default"]
        if DatabaseCapabilities.RAW_QUERIES in provider.capabilities:
            return

        dao = test_domain.repository_for(Widget)._dao
        with pytest.raises(NotSupportedError, match="does not support raw queries"):
            dao.query.raw("SELECT * FROM widget")

    def test_queryset_raw_succeeds_when_capable(self, test_domain):
        provider = provider_adapter(test_domain, "default")
        if DatabaseCapabilities.RAW_QUERIES not in provider.capabilities:
            return

        test_domain.repository_for(Widget).add(Widget(name="Sprocket", weight=10))

        dao = test_domain.repository_for(Widget)._dao
        if provider.__class__.__name__ == "MemoryDatabase":
            results = dao.query.raw('{"name":"Sprocket"}')
        else:
            schema_name = Widget.meta_.schema_name
            results = dao.query.raw(f"SELECT * FROM {schema_name}")

        assert results.total >= 1


class TestRawQueryErrorMessage:
    def test_error_includes_provider_details(self):

        class NoRawProvider(BaseDatabase, DatabasePort):
            @property
            def capabilities(self) -> DatabaseCapabilities:
                return DatabaseCapabilities.BASIC_STORAGE

            def get_session(self): ...
            def get_connection(self): ...
            def ping(self) -> bool:
                return True

            def health(self): ...
            def clear(self) -> None: ...
            def dao_for(self, entity_cls, model_cls): ...
            def new_session(self): ...
            def commit(self, session): ...
            def rollback(self, session): ...
            def model_for(self, entity_cls, model_cls=None): ...

        provider = NoRawProvider("analytics", None, {})

        with pytest.raises(NotSupportedError) as exc_info:
            provider.raw("SELECT 1")

        msg = str(exc_info.value)
        assert "analytics" in msg
        assert "NoRawProvider" in msg
        assert "does not support raw queries" in msg

    def test_raw_is_not_abstract_on_the_base_provider(self):
        """``BaseDatabase.raw`` is concrete: it raises for a provider without raw queries."""
        assert "raw" not in BaseDatabase.__abstractmethods__


class TestTransactionCapabilityWarnings:
    def test_simulated_transactions_logs_debug(self, test_domain, caplog):
        provider = test_domain.databases["default"]
        if DatabaseCapabilities.SIMULATED_TRANSACTIONS not in provider.capabilities:
            return

        from protean.core.unit_of_work import UnitOfWork

        with caplog.at_level(logging.DEBUG, logger="protean.core.unit_of_work"):
            uow = UnitOfWork()
            uow.start()
            uow.rollback()

        assert any(
            "simulated transactions" in record.message for record in caplog.records
        )

    def test_no_transactions_logs_warning(self, test_domain, caplog):
        provider = test_domain.databases["default"]
        if (
            DatabaseCapabilities.TRANSACTIONS in provider.capabilities
            or DatabaseCapabilities.SIMULATED_TRANSACTIONS in provider.capabilities
        ):
            return

        from protean.core.unit_of_work import UnitOfWork

        with caplog.at_level(logging.WARNING, logger="protean.core.unit_of_work"):
            uow = UnitOfWork()
            uow.start()
            uow.rollback()

        assert any(
            "does not support transactions" in record.message
            for record in caplog.records
        )

    def test_real_transactions_no_warning(self, test_domain, caplog):
        provider = test_domain.databases["default"]
        if DatabaseCapabilities.TRANSACTIONS not in provider.capabilities:
            return

        from protean.core.unit_of_work import UnitOfWork

        with caplog.at_level(logging.DEBUG, logger="protean.core.unit_of_work"):
            uow = UnitOfWork()
            uow.start()
            uow.rollback()

        transaction_messages = [
            record
            for record in caplog.records
            if "simulated transactions" in record.message
            or "does not support transactions" in record.message
        ]
        assert len(transaction_messages) == 0

    def test_real_transactions_skips_warning_branch(self, test_domain, caplog):
        from protean.core.unit_of_work import UnitOfWork

        provider = test_domain.databases["default"]
        real_caps = DatabaseCapabilities.RELATIONAL  # RELATIONAL includes TRANSACTIONS.

        with (
            caplog.at_level(logging.DEBUG, logger="protean.core.unit_of_work"),
            patch.object(
                type(provider),
                "capabilities",
                new_callable=PropertyMock,
                return_value=real_caps,
            ),
        ):
            uow = UnitOfWork()
            uow.start()
            uow.rollback()

        transaction_messages = [
            record
            for record in caplog.records
            if "simulated transactions" in record.message
            or "does not support transactions" in record.message
        ]
        assert len(transaction_messages) == 0


class TestQuerySetRawCapabilityGatingForced:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Widget)
        test_domain.init(traverse=False)

    def test_queryset_raw_raises_when_capability_removed(self, test_domain):
        dao = test_domain.repository_for(Widget)._dao
        provider = dao.provider

        caps_without_raw = provider.capabilities & ~DatabaseCapabilities.RAW_QUERIES

        with (
            patch.object(
                type(provider),
                "capabilities",
                new_callable=PropertyMock,
                return_value=caps_without_raw,
            ),
            pytest.raises(NotSupportedError, match="does not support raw queries"),
        ):
            dao.query.raw("SELECT * FROM widget")
