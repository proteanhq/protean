import tomllib
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from protean import (
    Aggregate,
    Command,
    Domain,
    Event,
    EventHandler,
    Projection,
    Projector,
)
from protean.adapters.broker.redis import RedisBroker
from protean.adapters.cache.redis import RedisCache
from protean.adapters.database.sqlalchemy import SqliteDatabase
from protean.adapters.event_store.message_db import MessageDBStore
from protean.core.projector import on
from protean.exceptions import ConfigurationError
from protean.fields import auto, field
from protean.ir.builder import validate_lint_table
from protean.ir.diagnostics import REGISTRY, DiagnosticCode
from protean.server import Engine
from protean.server.subscription.config_resolver import ConfigResolver
from protean.server.subscription.partitioned_stream_subscription import (
    PartitionedStreamSubscription,
)
from protean.server.subscription.profiles import SubscriptionType
from protean.utils.consume_idempotency import (
    ProcessedMessage,
    cleanup_processed_messages,
)
from protean.utils.outbox import RetryPolicy
from protean.utils.telemetry import init_telemetry, shutdown_telemetry
from tests.docs.support import DOCS_SRC, REPO_ROOT, load_example, table_defaults

pytestmark = pytest.mark.no_test_domain

EXAMPLES = DOCS_SRC / "reference/configuration/index"


class _Product(Aggregate):
    name: str | None = None


class _Reviewed(Event, part_of=_Product):
    product_id: str | None = None


class _ProductStats(Projection):
    product_id: str = auto(identifier=True)
    total_reviews: int = 0


class _StatsProjector(
    Projector,
    projector_for=_ProductStats,
    aggregates=[_Product],
    idempotent=True,
):
    @on(_Reviewed)
    def on_reviewed(self, event: _Reviewed) -> None: ...


@pytest.fixture
def no_env(monkeypatch):
    # The pytest plugin sets PROTEAN_ENV=test, which would apply a [test]
    # overlay. The base configuration is what these tests read first.
    monkeypatch.delenv("PROTEAN_ENV", raising=False)


@pytest.fixture
def load_toml(tmp_path, no_env):
    def load(name, domain_name="Config"):
        (tmp_path / "domain.toml").write_text((EXAMPLES / name).read_text())
        return Domain(root_path=str(tmp_path), name=domain_name)

    return load


def test_direct_config_sets_the_passed_keys():
    example = load_example("reference/configuration/index/001/domain.py")

    assert example.domain.config["identity_type"] == "uuid"
    assert example.domain.config["event_processing"] == "sync"
    # Keys not passed keep the framework defaults.
    assert example.domain.config["command_processing"] == "async"
    assert example.domain.config["databases"]["default"] == {"provider": "memory"}


def test_direct_config_reads_no_file_and_keeps_placeholders(tmp_path, no_env):
    (tmp_path / "domain.toml").write_text('identity_type = "integer"\n')

    domain = Domain(
        root_path=str(tmp_path),
        config={"databases": {"default": {"database_uri": "${DATABASE_URL}"}}},
    )

    # The domain.toml beside the domain is not read.
    assert domain.config["identity_type"] == "string"
    # The placeholder stays literal text, and the default provider is kept.
    assert domain.config["databases"]["default"] == {
        "provider": "memory",
        "database_uri": "${DATABASE_URL}",
    }


def test_direct_config_applies_the_protean_env_overlay(monkeypatch):
    monkeypatch.setenv("PROTEAN_ENV", "staging")

    domain = Domain(config={"staging": {"identity_type": "integer"}})

    assert domain.config["identity_type"] == "integer"


def test_pyproject_without_a_protean_table_ends_the_search(tmp_path, no_env):
    (tmp_path / "domain.toml").write_text('identity_type = "integer"\n')
    root = tmp_path / "app"
    root.mkdir()
    (root / "pyproject.toml").write_text('[project]\nname = "app"\n')

    domain = Domain(root_path=str(root))

    # The parent folder's domain.toml is not read.
    assert domain.config["identity_type"] == "string"


def test_unknown_top_level_table_is_ignored(tmp_path, no_env):
    (tmp_path / "domain.toml").write_text('[broker.redis]\nprovider = "redis"\n')

    domain = Domain(root_path=str(tmp_path))

    assert "broker" not in domain.config
    assert domain.config["brokers"] == {"default": {"provider": "inline"}}


def test_sample_base_values(load_toml):
    domain = load_toml("sample.toml")
    config = domain.config

    assert config["debug"] is True
    assert config["testing"] is True
    assert config["secret_key"] == "tvTpk3PAfkGr5x9!2sFU%XpW7bR8cwKA"
    assert config["identity_strategy"] == "uuid"
    assert config["identity_type"] == "string"
    assert config["event_processing"] == "sync"
    assert config["command_processing"] == "sync"
    assert config["databases"]["default"] == {"provider": "memory"}
    assert config["databases"]["memory"] == {"provider": "memory"}
    assert config["brokers"]["default"] == {"provider": "inline"}
    assert config["caches"]["default"]["provider"] == "memory"
    assert config["event_store"] == {"provider": "memory"}
    assert config["custom"] == {"foo": "bar"}
    assert domain.foo == "bar"
    assert config["telemetry"]["enabled"] is False


def test_sample_staging_overlay(load_toml, monkeypatch):
    monkeypatch.setenv("PROTEAN_ENV", "staging")
    domain = load_toml("sample.toml")
    config = domain.config

    assert config["event_processing"] == "async"
    assert config["command_processing"] == "sync"
    assert config["databases"]["default"] == {
        "provider": "sqlite",
        "database_uri": "sqlite:///test.db",
    }
    assert config["brokers"]["default"] == {
        "provider": "redis_pubsub",
        "URI": "redis://staging.example.com:6379/2",
    }
    assert domain.foo == "qux"


def test_sample_prod_overlay(load_toml, monkeypatch):
    monkeypatch.setenv("PROTEAN_ENV", "prod")
    domain = load_toml("sample.toml")
    config = domain.config

    assert config["event_processing"] == "async"
    assert config["command_processing"] == "async"
    assert config["databases"]["default"] == {
        "provider": "postgresql",
        "database_uri": "postgresql://postgres:postgres@localhost:5432/postgres",
    }
    assert config["brokers"]["default"] == {
        "provider": "redis_pubsub",
        "URI": "redis://prod.example.com:6379/2",
    }
    assert config["event_store"] == {
        "provider": "message_db",
        "database_uri": "postgresql://message_store@localhost:5433/message_store",
    }
    assert domain.foo == "quux"
    assert config["telemetry"] == {
        "enabled": True,
        "service_name": "my-service",
        "exporter": "otlp",
        "endpoint": "http://otel-collector:4317",
        "resource_attributes": {},
    }


def test_env_key_does_not_select_an_overlay(tmp_path, no_env):
    (tmp_path / "domain.toml").write_text(
        'env = "prod"\n' + (EXAMPLES / "sample.toml").read_text()
    )
    domain = Domain(root_path=str(tmp_path), name="Config")

    assert domain.config["env"] == "prod"
    assert domain.config["command_processing"] == "sync"
    assert domain.foo == "bar"


def _with_note(domain):
    class Note(Aggregate):
        body: str | None = field(max_length=100, default=None)

    domain.register(Note)

    domain.init(traverse=False)
    return Note


def test_field_defaults_sanitize_false_stores_raw_input(load_toml):
    domain = load_toml("field_defaults.toml")
    assert domain.config["field_defaults"] == {"sanitize": False}

    Note = _with_note(domain)
    with domain.domain_context():
        assert Note(body="<script>x</script>").body == "<script>x</script>"


def test_field_defaults_sanitize_true_cleans_unset_fields():
    domain = Domain(name="Config", config={"field_defaults": {"sanitize": True}})

    Note = _with_note(domain)
    with domain.domain_context():
        assert Note(body="<script>x</script>").body != "<script>x</script>"


def test_field_defaults_typo_is_rejected():
    with pytest.raises(ConfigurationError, match="must be a boolean") as exc:
        Domain(name="Config", config={"field_defaults": {"sanitize": "maybe"}})

    assert exc.value.code == DiagnosticCode.CONFIG_INVALID_FIELD_DEFAULTS


def test_field_defaults_empty_env_var_reads_as_false(tmp_path, no_env, monkeypatch):
    monkeypatch.delenv("SANITIZE", raising=False)
    (tmp_path / "domain.toml").write_text(
        '[field_defaults]\nsanitize = "${SANITIZE|}"\n'
    )
    domain = Domain(root_path=str(tmp_path), name="Config")

    assert domain.config["field_defaults"] == {"sanitize": ""}
    Note = _with_note(domain)
    with domain.domain_context():
        assert Note(body="<b>x</b>").body == "<b>x</b>"


def test_databases_and_provider_on_an_aggregate(load_toml, tmp_path, monkeypatch):
    domain = load_toml("databases.toml")
    assert domain.config["databases"] == {
        "default": {"provider": "memory"},
        "memory": {"provider": "memory"},
        "sqlite": {"provider": "sqlite", "database_uri": "sqlite:///test.db"},
    }

    example = load_example("reference/configuration/index/002/domain.py")
    assert example.User.meta_.database == "sqlite"
    example.domain.close()

    # The relative sqlite path is resolved from the working directory.
    monkeypatch.chdir(tmp_path)

    domain.register(example.User)
    domain.init(traverse=False)
    with domain.domain_context():
        provider = domain.databases["sqlite"]
        assert isinstance(provider._adapter, SqliteDatabase)
        assert domain.repository_for(example.User)._provider is provider


def test_caches_forward_pool_keys(load_toml):
    domain = load_toml("caches.toml")
    redis_conf = domain.config["caches"]["redis"]
    assert redis_conf == {
        "provider": "redis",
        "URI": "redis://127.0.0.1:6379/2",
        "TTL": 300,
        "max_connections": 50,
        "socket_timeout": 5,
        "socket_connect_timeout": 5,
        "retry_on_timeout": True,
    }
    assert domain.config["caches"]["default"]["provider"] == "memory"

    # Building the client does not connect to Redis.
    cache = RedisCache("redis", domain, dict(redis_conf))
    pool = cache.r.connection_pool
    assert pool.max_connections == 50
    assert pool.connection_kwargs["socket_timeout"] == 5
    assert pool.connection_kwargs["socket_connect_timeout"] == 5
    assert pool.connection_kwargs["retry_on_timeout"] is True


def test_brokers_keep_provider_names_and_key_casing(load_toml):
    domain = load_toml("brokers.toml")

    assert domain.config["brokers"] == {
        "default": {"provider": "inline"},
        "redis": {
            "provider": "redis",
            "URI": "redis://127.0.0.1:6379/0",
            "max_connections": 50,
            "socket_timeout": 5,
            "socket_connect_timeout": 5,
            "retry_on_timeout": True,
        },
    }

    # The pool keys reach the client's connection pool. Building the broker
    # does not connect to Redis.
    broker = RedisBroker("redis", domain, dict(domain.config["brokers"]["redis"]))
    pool = broker.redis_instance.connection_pool
    assert pool.max_connections == 50
    assert pool.connection_kwargs["socket_timeout"] == 5
    assert pool.connection_kwargs["socket_connect_timeout"] == 5
    assert pool.connection_kwargs["retry_on_timeout"] is True


def test_event_store_forwards_max_connections(load_toml):
    domain = load_toml("event_store.toml")
    conf = domain.config["event_store"]
    assert conf == {
        "provider": "message_db",
        "database_uri": "postgresql://message_store@localhost:5433/message_store",
        "max_connections": 20,
    }

    # The pool is opened lazily, on first use.
    store = MessageDBStore("default", domain, dict(conf))
    assert store._pool_kwargs == {"max_connections": 20}


def test_server_values(load_toml):
    domain = load_toml("server.toml")
    server = domain.config["server"]

    assert server["default_subscription_type"] == "stream"
    assert server["default_subscription_profile"] == "production"
    assert server["messages_per_tick"] == 100
    assert server["drain_timeout"] == 10
    assert server["reclaim_idle_seconds"] == 120
    assert server["stream_subscription"] == {
        "blocking_timeout_ms": 5000,
        "max_retries": 3,
        "retry_delay_seconds": 1,
        "enable_dlq": True,
    }
    assert server["event_store_subscription"] == {
        "position_update_interval": 10,
        "max_retries": 3,
        "retry_delay_seconds": 1,
        "enable_recovery": True,
        "recovery_interval_seconds": 30,
        "gap_timeout_seconds": 5,
    }
    assert server["broker_subscription"] == {
        "max_retries": 3,
        "retry_delay_seconds": 1,
        "enable_dlq": True,
    }
    assert server["version_retry"] == {
        "enabled": True,
        "max_retries": 3,
        "base_delay_seconds": 0.05,
        "max_delay_seconds": 1.0,
    }
    assert server["transient_retry"] == {
        "enabled": False,
        "max_retries": 3,
        "backoff": "exponential",
        "base_delay_seconds": 0.1,
        "max_delay_seconds": 5.0,
        "exceptions": [
            "builtins.ConnectionError",
            "builtins.TimeoutError",
            "protean.exceptions.SendError",
        ],
    }
    assert server["dlq"] == {
        "enabled": False,
        "retention_hours": 168,
        "alert_threshold": 100,
        "check_interval_seconds": 60,
        "alert_callback": "myapp.alerts.notify_oncall",
    }
    assert server["health"] == {
        "enabled": True,
        "host": "127.0.0.1",
        "port": 8080,
        "port_auto_increment": False,
    }
    assert server["priority_lanes"] == {
        "enabled": False,
        "threshold": 0,
        "backfill_suffix": "backfill",
    }
    assert server["subscriptions"] == {
        "OrderEventHandler": {
            "profile": "fast",
            "messages_per_tick": 50,
            "dlq_retention_hours": 72,
            "dlq_alert_threshold": 25,
        },
        "InventoryProjector": {
            "subscription_type": "event_store",
            "profile": "projection",
        },
    }
    assert domain.has_outbox is True


def test_server_handler_overrides_resolve(load_toml):
    domain = load_toml("server.toml")
    resolver = ConfigResolver(domain)

    class OrderEventHandler:
        pass

    class InventoryProjector:
        pass

    order = resolver.resolve(OrderEventHandler)
    # The `fast` profile sets these, over the server-wide defaults.
    assert order.subscription_type == SubscriptionType.STREAM
    assert order.blocking_timeout_ms == 100
    assert order.max_retries == 2
    # The handler's own keys override the profile.
    assert order.messages_per_tick == 50

    inventory = resolver.resolve(InventoryProjector)
    assert inventory.subscription_type == SubscriptionType.EVENT_STORE
    assert inventory.enable_dlq is False


def test_server_per_handler_dlq_overrides_resolve(load_toml):
    domain = load_toml("server.toml")

    class OrderEventHandler:
        pass

    order = ConfigResolver(domain).resolve(OrderEventHandler)

    assert order.dlq_retention_hours == 72
    assert order.dlq_alert_threshold == 25


@pytest.mark.parametrize(
    ("marker", "section"),
    [
        ("\n`[outbox]` keys:\n", ("outbox",)),
        ("\n`[outbox.retry]` keys:\n", ("outbox", "retry")),
        ("\n`[outbox.cleanup]` keys:\n", ("outbox", "cleanup")),
        ("\n#### Version Retry\n", ("server", "version_retry")),
        ("\n#### Transient Retry\n", ("server", "transient_retry")),
        ("\n#### DLQ Maintenance\n", ("server", "dlq")),
        ("\n#### Priority Lanes\n", ("server", "priority_lanes")),
    ],
)
def test_the_tables_state_every_default(no_env, marker, section):
    config = Domain(name="Defaults").config
    for key in section:
        config = config[key]
    # A nested table, such as `[outbox.retry]`, has a table of its own.
    expected = {k: v for k, v in config.items() if not isinstance(v, dict)}

    assert table_defaults("reference/configuration/index.md", marker) == expected


def test_the_outbox_sample_states_the_defaults(load_toml):
    domain = load_toml("outbox.toml")
    outbox = domain.config["outbox"]

    assert domain.config["server"]["default_subscription_type"] == "stream"
    assert domain.has_outbox is True
    sample = tomllib.loads((EXAMPLES / "outbox.toml").read_text())["outbox"]
    defaults = Domain(name="Defaults").config["outbox"]
    # The sample shows `max_tick_interval` commented out, because it is unset.
    # `enabled` has no default value.
    assert sample.pop("enabled") is True
    assert {"enabled": None, "max_tick_interval": None} | sample == defaults

    # The engine builds one outbox processor from these values for each
    # provider that stores an aggregate.
    class _Order(Aggregate):
        name: str | None = None

    domain.register(_Order)
    domain.init(traverse=False)
    processors = Engine(domain, test_mode=True)._outbox_processors
    assert processors
    for processor in processors.values():
        assert processor.broker_provider_name == "default"
        assert processor.messages_per_tick == outbox["messages_per_tick"]
        assert processor.tick_interval == outbox["tick_interval"]
        assert processor.retry_policy == RetryPolicy.from_config(outbox["retry"])
        assert processor.cleanup_config == outbox["cleanup"]


def test_outbox_is_off_when_no_setting_turns_it_on(no_env):
    assert Domain(name="Config", config={}).has_outbox is False


def test_telemetry_values(load_toml):
    domain = load_toml("telemetry.toml")

    assert domain.config["telemetry"] == {
        "enabled": True,
        "service_name": "my-service",
        "exporter": "otlp",
        "endpoint": "http://localhost:4317",
        "resource_attributes": {"deployment.environment": "production"},
    }

    # Building the providers does not contact the OTLP endpoint.
    tracer_provider = init_telemetry(domain)
    try:
        attributes = tracer_provider.resource.attributes
        assert attributes["service.name"] == "my-service"
        assert attributes["deployment.environment"] == "production"
    finally:
        shutdown_telemetry(domain)


def test_idempotency_values(load_toml):
    domain = load_toml("idempotency.toml")

    assert domain.config["idempotency"] == {
        "redis_url": "redis://localhost:6379/5",
        "ttl": 86400,
        "error_ttl": 60,
    }

    # The store keeps the TTLs whether or not Redis is reachable.
    store = domain.idempotency_store
    assert store._ttl == 86400
    assert store._error_ttl == 60


def test_idempotency_is_off_without_redis_url(no_env):
    domain = Domain(name="Config", config={})

    assert domain.config["idempotency"]["redis_url"] is None
    assert domain.idempotency_store.is_active is False


def test_consume_idempotency_values(load_toml):
    domain = load_toml("consume_idempotency.toml")

    assert domain.config["consume_idempotency"] == {
        "cleanup": {"retention_hours": 168, "batch_size": 5000}
    }

    # The cleanup helper prunes markers older than retention_hours.
    domain.register(_Product)
    domain.register(_Reviewed)
    domain.register(_ProductStats)
    domain.register(_StatsProjector)
    domain.init(traverse=False)
    with domain.domain_context():
        repo = domain._get_processed_message_repo("default")
        for message_id, hours_ago in (("inside", 160), ("outside", 176)):
            repo._dao.save(
                ProcessedMessage(
                    message_id=message_id,
                    handler="h",
                    processed_at=datetime.now(UTC) - timedelta(hours=hours_ago),
                )
            )

        assert cleanup_processed_messages(domain) == 1
        assert repo.is_processed("inside", "h")
        assert not repo.is_processed("outside", "h")


def test_logging_values(load_toml):
    domain = load_toml("logging.toml")

    assert domain.config["logging"]["level"] == "INFO"
    assert domain.config["logging"]["format"] == "auto"


def test_lint_values_are_valid(load_toml):
    domain = load_toml("lint.toml")
    lint = domain.config["lint"]

    assert lint == {
        "level": "warn",
        "aggregate_size_limit": 5,
        "handler_breadth_limit": 5,
        "check_infra_imports": False,
        "check_adapter_calls": False,
        "rules": ["my_app.lint.check_names"],
        "command_verbs": ["adjust", "void"],
        "suppressions": {"UNHANDLED_EVENT": 3},
    }
    assert validate_lint_table(lint) is None


@pytest.mark.parametrize(
    "bad",
    [
        {"rules": 5},
        {"aggregate_size_limit": "5"},
        {"aggregate_size_limit": "${AGG_LIMIT|8}"},
        {"check_infra_imports": "true"},
        {"command_verbs": ["void-it"]},
    ],
)
def test_lint_bad_values_are_errors(bad):
    assert validate_lint_table(bad) is not None


def test_command_verbs_is_documented_where_the_finding_points():
    docs = REPO_ROOT / "docs" / "reference"
    config_page = (docs / "configuration" / "index.md").read_text()
    fitness_page = (docs / "fitness-functions.md").read_text()
    fix = REGISTRY[DiagnosticCode.COMMAND_NOT_IMPERATIVE].fix

    assert "| `command_verbs` | list[str] |" in config_page
    assert "[`[lint].command_verbs`](configuration/index.md#lint)" in fitness_page
    assert "[lint].command_verbs" in fix


def test_observatory_retention(load_toml):
    domain = load_toml("observatory.toml")

    assert domain.config["observatory"] == {"trace_retention_days": 7}
    assert domain.trace_emitter._persist is True
    assert domain.trace_emitter._retention_ms == 7 * 86_400_000


def test_partitioning_values(load_toml):
    domain = load_toml("partitioning.toml")

    assert domain.config["server"]["partitioning"] == {
        "lease_ttl_ms": 15000,
        "heartbeat_interval_seconds": 3.0,
        "poll_interval_seconds": 0.25,
        "reap_idle_ms": 3600000,
    }

    # A partitioned subscription reads its lease and polling settings here.
    domain.init(traverse=False)

    class OrderHandler(EventHandler, stream_category="order"): ...

    domain.register(OrderHandler)

    subscription = PartitionedStreamSubscription(
        engine=SimpleNamespace(domain=domain, loop=None),
        stream_category="order",
        handler=OrderHandler,
    )
    assert subscription.lease_ttl_ms == 15000
    assert subscription.heartbeat_interval == 3.0
    assert subscription.poll_interval == 0.25
    assert subscription.reap_idle_ms == 3600000


def test_custom_attributes_become_domain_attributes(load_toml):
    domain = load_toml("custom.toml")

    assert domain.config["custom"]["FOO"] == "bar"
    assert domain.FOO == "bar"


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        (None, {"provider": "memory"}),
        ("staging", {"provider": "sqlite", "database_uri": "sqlite:///test.db"}),
        (
            "prod",
            {
                "provider": "postgresql",
                "database_uri": "postgresql://postgres:postgres@localhost:5432/postgres",
            },
        ),
    ],
)
def test_protean_env_selects_the_overlay(load_toml, monkeypatch, env, expected):
    if env:
        monkeypatch.setenv("PROTEAN_ENV", env)
    domain = load_toml("environments.toml")

    assert domain.config["databases"]["default"] == expected


@pytest.fixture
def no_database_variables(monkeypatch):
    for name in ("DB_USER", "DB_HOST", "DATABASE_URL"):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.usefixtures("no_database_variables")
@pytest.mark.parametrize(
    ("variables", "expected"),
    [
        pytest.param(
            {}, "postgresql://postgres@localhost:5432/myapp", id="defaults-when-unset"
        ),
        pytest.param(
            {"DB_USER": "app", "DB_HOST": "db"},
            "postgresql://app@db:5432/myapp",
            id="variables-win",
        ),
        pytest.param(
            {"DB_HOST": ""},
            "postgresql://postgres@:5432/myapp",
            id="empty-counts-as-set",
        ),
        pytest.param(
            {"PROTEAN_ENV": "production", "DATABASE_URL": "postgresql://prod/app"},
            "postgresql://prod/app",
            id="active-overlay",
        ),
    ],
)
def test_environment_variables_fill_placeholders(
    load_toml, monkeypatch, variables, expected
):
    for name, value in variables.items():
        monkeypatch.setenv(name, value)

    config = load_toml("environment_variables.toml").config

    assert config["databases"]["default"]["database_uri"] == expected


@pytest.mark.usefixtures("no_database_variables")
def test_an_unset_variable_without_a_default_raises(load_toml, monkeypatch):
    monkeypatch.setenv("PROTEAN_ENV", "production")

    with pytest.raises(ConfigurationError, match="DATABASE_URL is not set"):
        load_toml("environment_variables.toml")


def test_a_config_dictionary_keeps_placeholders_as_text():
    domain = Domain(config={"custom": {"FOO": "${UNSET_NAME}"}})

    assert domain.config["custom"]["FOO"] == "${UNSET_NAME}"


@pytest.mark.parametrize(
    "arguments, stored_as_asynchronous",
    [({}, False), ({"asynchronous": True}, True)],
)
def test_sync_leaves_an_unhandled_command_to_the_engine_only_when_asked(
    arguments, stored_as_asynchronous
):
    class Product(Aggregate):
        name: str | None = None

    class Restock(Command, part_of=Product):
        amount: int = 1

    domain = Domain(name="Stock", config={"command_processing": "sync"})
    domain.register(Product)
    domain.register(Restock)
    domain.init(traverse=False)
    try:
        with domain.domain_context():
            domain.process(Restock(), **arguments)
            (message,) = domain.event_store.read("$all")
    finally:
        domain.close()

    assert message.metadata.domain.asynchronous is stored_as_asynchronous
