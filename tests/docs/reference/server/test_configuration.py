import ast
import logging
from enum import Enum
from types import SimpleNamespace

import pytest

from protean import Aggregate, Command, CommandHandler, Domain, EventHandler, handle
from protean.exceptions import ConfigurationError
from protean.server import Engine
from protean.server.subscription.config_resolver import ConfigResolver
from protean.server.subscription.event_store_subscription import (
    DEFAULT_MAX_TICK_INTERVAL,
    EventStoreSubscription,
)
from protean.server.subscription.profiles import (
    PROFILE_DEFAULTS,
    SubscriptionProfile,
)
from protean.utils.mixins import _get_version_retry_config
from tests.docs.support import DOCS_SRC, REPO_ROOT, load_example, table_defaults
from tests.support.snippets import read_include

pytestmark = pytest.mark.no_test_domain

EXAMPLES = DOCS_SRC / "reference/server/configuration"


def shown_dict(spec: str) -> dict:
    """Return the dict literal the page shows for the section ``spec``."""
    return ast.literal_eval(
        read_include(f"reference/server/configuration/{spec}", [DOCS_SRC])
    )


def plain(config: dict) -> dict:
    """Turn enum values into their strings, as the page writes them."""
    return {
        key: value.value if isinstance(value, Enum) else value
        for key, value in config.items()
    }


def toml_domain(tmp_path, *names: str) -> Domain:
    """Build a domain from the page's TOML files, joined into one domain.toml."""
    text = "\n".join((EXAMPLES / name).read_text() for name in names)
    (tmp_path / "domain.toml").write_text(text)
    return Domain(root_path=str(tmp_path), name="Shop")


def resolve(domain: Domain, handler) -> dict:
    return plain(ConfigResolver(domain).resolve(handler).to_dict())


def bare_handler(name: str) -> type:
    """Return a handler class with no Meta options, so only the TOML configures it."""
    return type(name, (), {})


@pytest.mark.parametrize("name", ["production", "fast", "batch", "debug"])
def test_stream_profile_dicts_match_the_profile_defaults(name):
    load_example("reference/server/configuration/001/domain.py")
    defaults = plain(PROFILE_DEFAULTS[SubscriptionProfile(name)])
    # The page leaves out origin_stream, which is None in every profile.
    assert defaults.pop("origin_stream") is None

    assert shown_dict(f"001/domain.py:{name}") == defaults


def test_projection_profile_dict_matches_the_profile_defaults():
    shown = shown_dict("001/domain.py:projection")
    defaults = plain(PROFILE_DEFAULTS[SubscriptionProfile.PROJECTION])

    assert shown == {key: defaults[key] for key in shown}
    assert shown["subscription_type"] == "event_store"
    assert shown["enable_dlq"] is False


def test_custom_profile_inherits_fast_and_overrides_one_field(tmp_path):
    domain = toml_domain(tmp_path, "custom_profile.toml")

    assert domain.config["server"]["profiles"]["myfast"] == {
        "inherits": "fast",
        "messages_per_tick": 25,
    }


def test_a_handler_named_in_the_toml_uses_the_custom_profile(tmp_path):
    domain = toml_domain(tmp_path, "custom_profile_handler.toml")
    assert domain.config["server"]["subscriptions"]["NotificationHandler"] == {
        "profile": "myfast"
    }

    domain = toml_domain(tmp_path, "custom_profile.toml", "custom_profile_handler.toml")
    resolved = resolve(domain, bare_handler("NotificationHandler"))

    assert resolved["messages_per_tick"] == 25
    # Every other field comes from the inherited `fast` profile.
    assert resolved["blocking_timeout_ms"] == 100
    assert resolved["max_retries"] == 2
    assert resolved["retry_delay_seconds"] == 0


def test_a_custom_profile_cannot_reuse_a_built_in_name(tmp_path):
    (tmp_path / "domain.toml").write_text(
        "[server.profiles.fast]\nmessages_per_tick = 25\n"
    )
    domain = Domain(root_path=str(tmp_path), name="Shop")

    with pytest.raises(ConfigurationError, match="shadows a built-in profile name"):
        resolve(domain, bare_handler("NotificationHandler"))


def test_a_custom_profile_cannot_set_a_field_outside_the_allowed_list(tmp_path):
    (tmp_path / "domain.toml").write_text("[server.profiles.myfast]\nbatch_size = 25\n")
    domain = Domain(root_path=str(tmp_path), name="Shop")

    with pytest.raises(
        ConfigurationError, match="has unknown field\\(s\\): batch_size"
    ):
        resolve(domain, bare_handler("NotificationHandler"))


def test_a_custom_profile_can_only_inherit_from_a_built_in(tmp_path):
    (tmp_path / "domain.toml").write_text(
        "[server.profiles.base]\nmessages_per_tick = 5\n\n"
        '[server.profiles.myfast]\ninherits = "base"\n'
    )
    domain = Domain(root_path=str(tmp_path), name="Shop")

    with pytest.raises(
        ConfigurationError, match="inherits from 'base', which is not a built-in"
    ):
        resolve(domain, bare_handler("NotificationHandler"))


def test_meta_subscription_type_wins_over_meta_subscription_profile():
    domain = Domain(name="Shop")
    handler = type(
        "OrderEventHandler",
        (),
        {
            "meta_": SimpleNamespace(
                subscription_profile="projection", subscription_type="stream"
            )
        },
    )

    resolved = resolve(domain, handler)

    assert resolved["subscription_type"] == "stream"
    # The rest still comes from the `projection` profile.
    assert resolved["messages_per_tick"] == 100
    assert resolved["position_update_interval"] == 10


def test_subscription_config_wins_over_meta_subscription_type():
    domain = Domain(name="Shop")
    handler = type(
        "OrderEventHandler",
        (),
        {
            "meta_": SimpleNamespace(
                subscription_type="event_store",
                subscription_config={"subscription_type": "stream"},
            )
        },
    )

    assert resolve(domain, handler)["subscription_type"] == "stream"


def test_decorator_options_combine_profile_and_config():
    example = load_example("reference/server/configuration/002/domain.py")

    resolved = resolve(example.domain, example.OrderEventHandler)

    assert resolved["subscription_type"] == "stream"
    # subscription_config overrides the profile.
    assert resolved["messages_per_tick"] == 50
    assert resolved["enable_dlq"] is True
    # The rest comes from the `production` profile.
    assert resolved["blocking_timeout_ms"] == 5000


def test_server_toml_sets_server_wide_values_and_handler_overrides(tmp_path):
    domain = toml_domain(tmp_path, "server.toml")
    server = domain.config["server"]

    assert server["default_subscription_type"] == "stream"
    assert server["default_subscription_profile"] == "production"
    assert server["messages_per_tick"] == 100
    expected_tables = {
        "stream_subscription": {
            "blocking_timeout_ms": 5000,
            "max_retries": 3,
            "retry_delay_seconds": 1,
            "enable_dlq": True,
            "circuit_breaker_threshold": 10,
            "circuit_breaker_reset_seconds": 60,
        },
        "event_store_subscription": {
            "position_update_interval": 10,
            "max_retries": 3,
            "retry_delay_seconds": 1,
            "enable_recovery": True,
            "recovery_interval_seconds": 30,
            "gap_timeout_seconds": 5,
        },
        "broker_subscription": {
            "max_retries": 3,
            "retry_delay_seconds": 1,
            "enable_dlq": True,
        },
        "version_retry": {
            "enabled": True,
            "max_retries": 3,
            "base_delay_seconds": 0.05,
            "max_delay_seconds": 1.0,
        },
    }
    for table, expected in expected_tables.items():
        assert {key: server[table][key] for key in expected} == expected

    order_handler = resolve(domain, bare_handler("OrderEventHandler"))
    assert order_handler["subscription_type"] == "stream"
    assert order_handler["messages_per_tick"] == 50
    # These come from the handler's `fast` profile.
    assert order_handler["blocking_timeout_ms"] == 100
    assert order_handler["max_retries"] == 2

    projector = resolve(domain, bare_handler("InventoryProjector"))
    assert projector["subscription_type"] == "event_store"
    assert projector["enable_dlq"] is False

    # A handler the TOML does not name gets the server-level defaults.
    other = resolve(domain, bare_handler("OtherHandler"))
    assert other["subscription_type"] == "stream"
    assert other["messages_per_tick"] == 100
    assert other["blocking_timeout_ms"] == 5000
    assert other["retry_delay_seconds"] == 1
    assert other["circuit_breaker_reset_seconds"] == 60
    assert other["position_update_interval"] == 10

    # The event store subscription reads its recovery settings from the TOML.
    domain.init(traverse=False)
    subscription = EventStoreSubscription(
        engine=SimpleNamespace(domain=domain, loop=None),
        stream_category="inventory",
        handler=bare_handler("InventoryProjector"),
    )
    assert subscription.enable_recovery is True
    assert subscription.recovery_interval_seconds == 30
    assert subscription.gap_timeout_seconds == 5
    assert subscription.max_retries == 3
    assert subscription.retry_delay_seconds == 1

    # The handler-level version conflict retry reads [server.version_retry].
    with domain.domain_context():
        assert _get_version_retry_config() == expected_tables["version_retry"]


@pytest.mark.parametrize(
    "environment, subscription_type, messages_per_tick, max_retries",
    [
        (None, "event_store", 100, 3),
        ("prod", "stream", 200, 5),
        ("staging", "stream", 50, 3),
    ],
)
def test_environment_sections_override_the_server_settings(
    tmp_path,
    monkeypatch,
    environment,
    subscription_type,
    messages_per_tick,
    max_retries,
):
    if environment is None:
        monkeypatch.delenv("PROTEAN_ENV", raising=False)
    else:
        monkeypatch.setenv("PROTEAN_ENV", environment)

    domain = toml_domain(tmp_path, "environments.toml")
    resolved = resolve(domain, bare_handler("OrderEventHandler"))

    assert resolved["subscription_type"] == subscription_type
    assert resolved["messages_per_tick"] == messages_per_tick
    assert resolved["max_retries"] == max_retries
    if environment == "prod":
        assert domain.config["server"]["stream_subscription"]["enable_dlq"] is True


@pytest.mark.parametrize(
    "handler, section",
    [
        ("OrderEventHandler", "production_resolved"),
        ("NotificationEventHandler", "fast_resolved"),
        ("OrderSummaryProjector", "projector_resolved"),
    ],
)
def test_examples_resolve_to_the_config_the_page_shows(handler, section):
    example = load_example("reference/server/configuration/003/domain.py")

    resolved = resolve(example.domain, getattr(example, handler))
    shown = shown_dict(f"003/domain.py:{section}")

    assert {key: resolved[key] for key in shown} == shown


def test_origin_stream_filter_reaches_the_subscription():
    example = load_example("reference/server/configuration/003/domain.py")

    resolved = resolve(example.domain, example.UserActionNotificationHandler)

    assert resolved["subscription_type"] == "event_store"
    assert resolved["origin_stream"] == "shop::user_actions"
    assert example.UserActionNotificationHandler.meta_.stream_category == "shop::order"


def test_mixed_example_resolves_to_the_config_the_page_shows(tmp_path):
    example = load_example("reference/server/configuration/004/domain.py")
    domain = toml_domain(tmp_path, "mixed.toml")

    resolved = resolve(domain, example.SpecialHandler)
    shown = shown_dict("004/domain.py:special_resolved")

    assert {key: resolved[key] for key in shown} == shown


def test_debug_profile_named_on_a_handler_applies_in_full(tmp_path):
    domain = toml_domain(tmp_path, "development.toml")
    resolved = resolve(domain, bare_handler("OrderEventHandler"))

    debug = plain(PROFILE_DEFAULTS[SubscriptionProfile.DEBUG])
    assert {key: resolved[key] for key in debug} == debug


def test_debug_as_default_subscription_profile_changes_nothing():
    handler = bare_handler("OrderEventHandler")
    with_debug = Domain(
        name="Shop", config={"server": {"default_subscription_profile": "debug"}}
    )
    without = Domain(name="Shop")

    # The built-in server-level defaults set the fields `debug` sets.
    assert resolve(with_debug, handler) == resolve(without, handler)


def _fields_changed_by_default_profile(server: dict) -> dict:
    handler = bare_handler("OrderEventHandler")
    stream = {"default_subscription_type": "stream"}
    with_profile = resolve(
        Domain(name="Shop", config={"server": {**stream, **server}}), handler
    )
    without = resolve(Domain(name="Shop", config={"server": stream}), handler)
    return {
        k: (with_profile[k], without[k])
        for k in with_profile
        if with_profile[k] != without[k]
    }


@pytest.mark.parametrize("profile", sorted(p.value for p in SubscriptionProfile))
def test_a_built_in_default_profile_changes_no_field(profile):
    assert (
        _fields_changed_by_default_profile({"default_subscription_profile": profile})
        == {}
    )


def test_a_default_custom_profile_sets_only_fields_the_server_defaults_leave_unset():
    changed = _fields_changed_by_default_profile(
        {
            "default_subscription_profile": "careful",
            "profiles": {
                "careful": {
                    "inherits": "debug",
                    "circuit_breaker_threshold": 3,
                    "messages_per_tick": 1,
                }
            },
        }
    )

    assert changed == {"circuit_breaker_threshold": (3, 10)}


def test_option_tables_show_the_defaults_a_bare_domain_resolves_to():
    resolved = resolve(Domain(name="Shop"), bare_handler("OrderEventHandler"))

    assert resolved["subscription_type"] == "event_store"
    assert resolved["messages_per_tick"] == 100
    assert resolved["tick_interval"] == 0
    assert resolved["blocking_timeout_ms"] == 100
    assert resolved["max_retries"] == 3
    assert resolved["retry_delay_seconds"] == 1
    # enable_dlq defaults to true, and the event_store subscription type sets it to false.
    assert resolved["enable_dlq"] is False
    assert resolved["circuit_breaker_threshold"] == 10
    assert resolved["circuit_breaker_reset_seconds"] == 60
    assert resolved["position_update_interval"] == 10
    assert resolved["origin_stream"] is None


def test_the_event_store_subscription_table_states_every_default():
    domain = load_example("guides/server/dead-letter-queues/001/domain.py").domain
    domain.config["server"]["default_subscription_type"] = "event_store"
    domain.config["outbox"]["enabled"] = False
    domain.init()
    [subscription] = Engine(domain, test_mode=True)._subscriptions.values()

    shown = table_defaults(
        "reference/server/configuration.md", "\nprofile cannot override them.\n"
    )

    assert shown.pop("max_tick_interval") == DEFAULT_MAX_TICK_INTERVAL
    assert shown == {name: getattr(subscription, name) for name in shown}
    settings = Domain(name="Shop").config["server"]["event_store_subscription"]
    assert settings.keys() - {"position_update_interval"} <= shown.keys()


def test_the_broker_subscription_table_states_every_default():
    shown = table_defaults(
        "reference/server/configuration.md", "\n### BrokerSubscription options\n"
    )

    assert shown == Domain(name="Shop").config["server"]["broker_subscription"]


def _error_shown_under(heading: str) -> str:
    """Return the error text of the page section, without its line breaks."""
    page = (REPO_ROOT / "docs/reference/server/configuration.md").read_text()
    section = page.split(f"\n### {heading}\n")[1].split("\n### ")[0]
    block = section.split("```text\n")[1].split("```")[0]
    return " ".join(block.split()).removeprefix("ConfigurationError: ")


def _register_shop(domain, **options):
    class Order(Aggregate):
        total: float | None = None

    class PlaceOrder(Command, part_of=Order):
        order_id: str

    class OrderEventHandler(EventHandler, part_of=Order, **options): ...

    class OrderCommandHandler(CommandHandler, part_of=Order, **options):
        @handle(PlaceOrder)
        def place(self, command: PlaceOrder) -> None: ...

    domain.register(Order)
    domain.register(PlaceOrder)
    return PlaceOrder, OrderEventHandler, OrderCommandHandler


SYNC = {"event_processing": "sync", "command_processing": "sync"}


def test_the_page_shows_the_error_for_a_stream_handler_without_an_outbox():
    domain = Domain(name="Shop", config=SYNC)
    _, handler, _ = _register_shop(domain, subscription_type="stream")
    domain.register(handler)

    with pytest.raises(ConfigurationError) as error:
        domain.init(traverse=False)

    assert str(error.value) == _error_shown_under("Stream handler without an outbox")


def test_the_page_shows_the_error_for_an_outbox_with_no_reader():
    domain = Domain(name="Shop", config={"outbox": {"enabled": True}})

    with pytest.raises(ConfigurationError) as error:
        domain.init(traverse=False)

    assert str(error.value) == _error_shown_under("Outbox with no reader")


def test_the_page_shows_the_error_for_an_async_command_with_the_outbox_off():
    domain = Domain(name="Shop", config=SYNC | {"outbox": {"enabled": False}})
    command, _, handler = _register_shop(domain, subscription_type="stream")
    domain.register(handler)
    domain.init(traverse=False)

    with domain.domain_context(), pytest.raises(ConfigurationError) as error:
        domain.process(command(order_id="1"), asynchronous=True)

    assert str(error.value) == _error_shown_under(
        "Asynchronous command with the outbox off"
    )


def test_unknown_external_broker_fails_engine_startup(tmp_path):
    (tmp_path / "domain.toml").write_text(
        '[server]\ndefault_subscription_type = "stream"\n\n'
        '[outbox]\nenabled = true\nexternal_brokers = ["nonexistent_broker"]\n'
    )
    domain = Domain(root_path=str(tmp_path), name="Shop")
    domain.init(traverse=False)

    with pytest.raises(
        ValueError,
        match="External broker 'nonexistent_broker' configured in "
        "outbox.external_brokers but not found in domain broker configuration",
    ):
        Engine(domain, test_mode=True)


def test_published_events_without_external_brokers_log_a_warning(caplog):
    example = load_example("reference/server/configuration/002/domain.py")
    example.domain.register(
        type(
            "OrderPaid",
            (example.OrderCreated,),
            {},
            part_of=example.Order,
            published=True,
        )
    )

    with caplog.at_level(logging.WARNING):
        example.domain.init()

    assert (
        "Domain has published events but no external_brokers configured "
        "in outbox settings. Published events will only be dispatched internally."
    ) in caplog.text


def test_unknown_profile_fails_at_init():
    example = load_example("reference/server/configuration/002/domain.py")
    example.OrderEventHandler.meta_.subscription_profile = "nonexistent"

    with pytest.raises(
        ConfigurationError,
        match="Unknown subscription profile 'nonexistent'. "
        "Valid profiles: batch, debug, fast, production, projection",
    ):
        example.domain.init()


def test_unknown_subscription_type_falls_back_to_event_store_with_a_warning(caplog):
    example = load_example("reference/server/configuration/002/domain.py")
    example.OrderEventHandler.meta_.subscription_type = "invalid"
    example.domain.config["outbox"]["enabled"] = False
    example.domain.init()

    with caplog.at_level(logging.WARNING):
        config = ConfigResolver(example.domain).resolve(example.OrderEventHandler)

    assert config.subscription_type.value == "event_store"
    assert "Unknown subscription type 'invalid', defaulting to EVENT_STORE" in (
        caplog.text
    )


def test_enable_dlq_is_turned_off_for_an_event_store_subscription():
    example = load_example("reference/server/configuration/002/domain.py")
    example.OrderEventHandler.meta_.subscription_type = "event_store"
    example.OrderEventHandler.meta_.subscription_config = {
        "enable_dlq": True,
        "messages_per_tick": 25,
    }
    example.domain.config["outbox"]["enabled"] = False
    example.domain.init()

    config = ConfigResolver(example.domain).resolve(example.OrderEventHandler)

    assert config.subscription_type.value == "event_store"
    assert config.enable_dlq is False
    assert config.messages_per_tick == 25
