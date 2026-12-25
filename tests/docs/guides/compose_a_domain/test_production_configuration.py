from collections.abc import Callable

import pytest

from protean import Domain
from protean.adapters.database.elasticsearch import ESDatabase
from protean.exceptions import ConfigurationError
from protean.infra import registry
from tests.docs.support import (
    DOCS_SRC,
    assert_process_runs_the_handler,
    domain_from_config,
    load_example,
    set_protean_env,
)

pytestmark = pytest.mark.no_test_domain


def test_aggregate_is_stored_through_the_named_database():
    example = load_example(
        "guides/compose-a-domain/production-configuration/001/domain.py"
    )

    assert example.ProductSearch.meta_.database == "analytics"

    with example.domain.domain_context():
        repo = example.domain.repository_for(example.ProductSearch)
        assert repo._provider is example.domain.databases["analytics"]

        product = example.ProductSearch()
        repo.add(product)
        assert repo.get(product.id).id == product.id


MULTIPLE = "guides/compose-a-domain/production-configuration/multiple_databases.toml"


def _base_urls(domain, name):
    """Build the provider ``name`` without ``domain.init()`` and return its node base URLs.

    ``domain.init()`` would ping the documented hosts, which are not the test service.
    """
    conn_info = dict(domain.config["databases"][name])
    provider = registry.databases.get(conn_info["provider"])(name, domain, conn_info)
    assert type(provider) is ESDatabase
    return [node.base_url for node in provider._client.transport.node_pool.all()]


@pytest.mark.elasticsearch
def test_analytics_database_defaults_to_localhost(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://postgres:postgres@db:5432/app")
    monkeypatch.delenv("ES_HOST", raising=False)
    domain = domain_from_config(MULTIPLE, tmp_path)

    assert _base_urls(domain, "analytics") == ["http://localhost:9200"]


@pytest.mark.elasticsearch
def test_analytics_database_reads_es_host(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://postgres:postgres@db:5432/app")
    monkeypatch.setenv("ES_HOST", "http://es:9200")
    domain = domain_from_config(MULTIPLE, tmp_path)

    assert _base_urls(domain, "analytics") == ["http://es:9200"]


def test_default_database_reads_database_url(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://postgres:postgres@db:5432/app")
    domain = domain_from_config(MULTIPLE, tmp_path)

    assert domain.config["databases"]["default"] == {
        "provider": "postgresql",
        "database_uri": "postgresql://postgres:postgres@db:5432/app",
    }


ENVIRONMENTS = "guides/compose-a-domain/production-configuration/environments.toml"
URLS = {
    "DATABASE_URL": "postgresql://postgres:postgres@db:5432/app",
    "REDIS_URL": "redis://cache:6379/0",
    "MESSAGE_DB_URL": "postgresql://message_store@store:5433/message_store",
}


@pytest.fixture(autouse=True)
def _unset_urls(monkeypatch):
    # A URL from the shell would otherwise reach the domain.
    for name in URLS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def environments_domain(tmp_path, monkeypatch) -> Callable[[str | None], Domain]:
    def _build(env: str | None) -> Domain:
        set_protean_env(monkeypatch, env)
        return domain_from_config(ENVIRONMENTS, tmp_path)

    return _build


def test_production_overlay_reads_the_urls_and_processes_async(
    environments_domain, monkeypatch
):
    for name, value in URLS.items():
        monkeypatch.setenv(name, value)
    # ``domain.init()`` would connect to the hosts, so the test reads the config.
    config = environments_domain("production").config

    assert config["databases"]["default"] == {
        "provider": "postgresql",
        "database_uri": URLS["DATABASE_URL"],
    }
    assert config["brokers"]["default"] == {
        "provider": "redis",
        "URI": URLS["REDIS_URL"],
    }
    assert config["event_store"] == {
        "provider": "message_db",
        "database_uri": URLS["MESSAGE_DB_URL"],
    }
    assert config["event_processing"] == "async"
    assert config["command_processing"] == "async"


@pytest.mark.parametrize("missing", sorted(URLS))
def test_production_overlay_refuses_an_unset_url(
    environments_domain, monkeypatch, missing
):
    for name, value in URLS.items():
        if name != missing:
            monkeypatch.setenv(name, value)

    with pytest.raises(ConfigurationError, match=missing):
        environments_domain("production")


LOCAL_ENVS = pytest.mark.parametrize("env", [None, "test"], ids=["unset", "test"])


@LOCAL_ENVS
def test_base_and_test_overlay_use_memory_adapters_and_sync_processing(
    environments_domain, env
):
    config = environments_domain(env).config

    assert config["databases"]["default"]["provider"] == "memory"
    assert config["brokers"]["default"]["provider"] == "inline"
    assert config["event_store"]["provider"] == "memory"
    assert config["event_processing"] == "sync"
    assert config["command_processing"] == "sync"


@LOCAL_ENVS
def test_base_and_test_overlay_handle_a_command_before_process_returns(
    environments_domain, env
):
    assert_process_runs_the_handler(environments_domain(env))


def test_test_overlay_sets_sync_processing_over_an_async_base(tmp_path, monkeypatch):
    # The base sets the same values as ``[test]``, so only an async base shows
    # that the overlay applies.
    sync = 'event_processing = "sync"\ncommand_processing = "sync"\n'
    text = (DOCS_SRC / ENVIRONMENTS).read_text(encoding="utf-8")
    assert text.count(sync) == 2
    async_base = text.replace(sync, sync.replace("sync", "async"), 1)
    set_protean_env(monkeypatch, "test")

    config = domain_from_config(ENVIRONMENTS, tmp_path, text=async_base).config

    assert config["event_processing"] == "sync"
    assert config["command_processing"] == "sync"
