"""The engine checks a real SQLite file for its outbox table at startup."""

import pytest
import sqlalchemy as sa

from protean import Aggregate, Engine
from protean.domain import Domain
from protean.exceptions import ConfigurationError
from protean.fields import String
from tests.shared import provider_adapter


class Record(Aggregate):
    name = String()


@pytest.fixture
def domain(tmp_path):
    domain = Domain(name="Test")
    domain.config["databases"]["default"] = {
        "provider": "sqlite",
        "database_uri": f"sqlite:///{tmp_path / 'test.db'}",
    }
    domain.config["server"]["default_subscription_type"] = "stream"
    domain.register(Record)
    domain.init(traverse=False)

    with domain.domain_context():
        yield domain
        domain.drop_database()
        domain.close()


@pytest.mark.sqlite
@pytest.mark.no_test_domain
class TestEngineOutboxTableOnSqlite:
    def test_engine_stops_when_the_outbox_table_is_missing(self, domain):
        with pytest.raises(ConfigurationError) as exc:
            Engine(domain, test_mode=True)

        assert str(exc.value) == (
            "Outbox table not found for provider 'default'. "
            "Run 'protean db setup' to create it, or 'protean db migrate' and "
            "'protean db upgrade' on a database under migrations."
        )
        assert "setup-outbox" not in str(exc.value)

    def test_setup_database_creates_the_outbox_table(self, domain):
        engine = provider_adapter(domain, "default")._engine
        assert "outbox" not in sa.inspect(engine).get_table_names()

        domain.setup_database()

        table_names = sa.inspect(engine).get_table_names()
        assert "outbox" in table_names
        assert "record" in table_names

    def test_engine_starts_once_the_outbox_table_exists(self, domain):
        domain.setup_database()

        engine = Engine(domain, test_mode=True)

        assert "outbox-processor-default-to-default" in engine._outbox_processors


@pytest.mark.sqlite
@pytest.mark.no_test_domain
def test_engine_skips_the_check_when_the_outbox_is_off(tmp_path):
    domain = Domain(name="Test")
    domain.config["databases"]["default"] = {
        "provider": "sqlite",
        "database_uri": f"sqlite:///{tmp_path / 'test.db'}",
    }
    domain.config["server"]["default_subscription_type"] = "event_store"
    domain.register(Record)
    domain.init(traverse=False)

    with domain.domain_context():
        try:
            engine = Engine(domain, test_mode=True)

            assert engine._outbox_processors == {}
        finally:
            domain.close()
