import pytest

from tests.docs.support import domain_from_config

pytestmark = pytest.mark.no_test_domain

CONFIG = "patterns/dual-mode-testing/domain.toml"


@pytest.fixture
def config_in(tmp_path, monkeypatch):
    def _load(env):
        if env is None:
            monkeypatch.delenv("PROTEAN_ENV", raising=False)
        else:
            monkeypatch.setenv("PROTEAN_ENV", env)
        return domain_from_config(CONFIG, tmp_path).config

    return _load


def test_the_base_configuration_names_real_adapters(config_in):
    config = config_in(None)

    assert config["databases"]["default"] == {
        "provider": "postgresql",
        "database_uri": "postgresql://localhost/myapp_local",
    }
    assert config["event_store"]["provider"] == "message_db"
    assert config["brokers"]["default"]["provider"] == "redis"
    assert config["event_processing"] == "async"
    assert config["command_processing"] == "async"


def test_the_test_overlay_changes_the_database_uri_and_the_sync_modes(config_in):
    config = config_in("test")

    assert config["databases"]["default"] == {
        "provider": "postgresql",
        "database_uri": "postgresql://localhost/myapp_test",
    }
    assert config["event_store"]["provider"] == "message_db"
    assert config["brokers"]["default"]["provider"] == "redis"
    assert config["event_processing"] == "sync"
    assert config["command_processing"] == "sync"


def test_the_memory_overlay_replaces_every_provider(config_in):
    config = config_in("memory")

    assert config["databases"]["default"]["provider"] == "memory"
    assert config["event_store"]["provider"] == "memory"
    assert config["brokers"]["default"]["provider"] == "inline"
    assert config["event_processing"] == "sync"
    assert config["command_processing"] == "sync"
