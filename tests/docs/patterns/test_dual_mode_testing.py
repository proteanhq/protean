from collections.abc import Callable

import pytest

from protean import Domain
from protean.adapters.broker.inline import InlineBroker
from protean.adapters.database.memory import MemoryDatabase
from protean.adapters.event_store.memory import MemoryEventStore
from protean.domain.config import Config2
from tests.docs.support import (
    assert_process_runs_the_handler,
    domain_from_config,
    initialized,
    set_protean_env,
)
from tests.shared import provider_adapter

pytestmark = pytest.mark.no_test_domain

CONFIG = "patterns/dual-mode-testing/domain.toml"


@pytest.fixture
def domain_in(tmp_path, monkeypatch) -> Callable[[str | None], Domain]:
    def _load(env: str | None) -> Domain:
        set_protean_env(monkeypatch, env)
        return domain_from_config(CONFIG, tmp_path)

    return _load


@pytest.fixture
def config_in(domain_in) -> Callable[[str | None], Config2]:
    return lambda env: domain_in(env).config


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


@pytest.fixture
def memory_domain(domain_in) -> Domain:
    domain = domain_in("memory")
    # A real provider left in the config would make init() reach its service.
    assert [
        domain.config["databases"]["default"]["provider"],
        domain.config["event_store"]["provider"],
        domain.config["brokers"]["default"]["provider"],
    ] == ["memory", "memory", "inline"]
    return domain


def test_the_memory_overlay_builds_the_memory_adapters(memory_domain):
    with initialized(memory_domain) as domain:
        assert type(provider_adapter(domain)) is MemoryDatabase
        assert type(domain.brokers["default"]._adapter) is InlineBroker
        assert type(domain.event_store._adapter) is MemoryEventStore


def test_the_memory_overlay_handles_a_command_before_process_returns(memory_domain):
    assert_process_runs_the_handler(memory_domain)
