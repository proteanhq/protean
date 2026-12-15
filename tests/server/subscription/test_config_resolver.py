import logging

import pytest

from protean import Aggregate, CommandHandler, EventHandler
from protean.exceptions import ConfigurationError
from protean.fields import Identifier, String
from protean.server.subscription.config_resolver import ConfigResolver
from protean.server.subscription.profiles import (
    DEFAULT_CONFIG,
    PROFILE_DEFAULTS,
    SubscriptionProfile,
    SubscriptionType,
)


class Order(Aggregate):
    order_id: Identifier(identifier=True)
    customer_name: String()


class TestConfigResolverInitialization:
    def test_resolver_holds_domain_and_server_config(self, test_domain):
        resolver = ConfigResolver(test_domain)
        assert resolver._domain is test_domain
        assert isinstance(resolver.server_config, dict)
        assert "default_subscription_type" in resolver.server_config


class TestConfigResolverHardcodedDefaults:
    def test_uses_hardcoded_defaults_when_no_config(self, test_domain):
        class MinimalHandler(EventHandler, part_of=Order):
            pass

        test_domain.register(MinimalHandler)

        resolver = ConfigResolver(test_domain)
        config = resolver.resolve(MinimalHandler)

        # The default server config sets messages_per_tick to 100. The same config
        # sets max_retries, retry_delay_seconds and position_update_interval to the
        # DEFAULT_CONFIG values.
        assert config.max_retries == DEFAULT_CONFIG["max_retries"]
        assert config.retry_delay_seconds == DEFAULT_CONFIG["retry_delay_seconds"]
        assert (
            config.position_update_interval
            == DEFAULT_CONFIG["position_update_interval"]
        )

    @pytest.mark.no_test_domain
    def test_pure_hardcoded_defaults_without_server_config(self):
        from protean.domain import Domain

        domain = Domain(name="Minimal")
        domain.config["server"] = {}

        class MinimalHandler(EventHandler, stream_category="$all"):
            pass

        domain.register(MinimalHandler)

        domain._initialize()

        resolver = ConfigResolver(domain)
        config = resolver.resolve(MinimalHandler)

        assert config.subscription_type == SubscriptionType.STREAM
        assert config.messages_per_tick == DEFAULT_CONFIG["messages_per_tick"]
        assert config.tick_interval == DEFAULT_CONFIG["tick_interval"]
        assert config.max_retries == DEFAULT_CONFIG["max_retries"]
        assert config.enable_dlq == DEFAULT_CONFIG["enable_dlq"]


class TestConfigResolverServerDefaults:
    @pytest.mark.parametrize(
        "path, value, attr, expected",
        [
            (
                ("default_subscription_type",),
                "stream",
                "subscription_type",
                SubscriptionType.STREAM,
            ),
            (
                ("stream_subscription", "blocking_timeout_ms"),
                8000,
                "blocking_timeout_ms",
                8000,
            ),
            (("stream_subscription", "max_retries"), 7, "max_retries", 7),
            (
                ("event_store_subscription", "position_update_interval"),
                25,
                "position_update_interval",
                25,
            ),
            (("messages_per_tick",), 75, "messages_per_tick", 75),
        ],
    )
    def test_applies_server_setting(self, test_domain, path, value, attr, expected):
        section = test_domain.config["server"]
        for key in path[:-1]:
            section = section[key]
        section[path[-1]] = value

        class TestHandler(EventHandler, part_of=Order):
            pass

        test_domain.register(TestHandler)

        resolver = ConfigResolver(test_domain)
        config = resolver.resolve(TestHandler)

        assert getattr(config, attr) == expected

    @pytest.mark.no_test_domain
    def test_applies_server_default_subscription_profile(self):
        from protean.domain import Domain

        domain = Domain(name="ProfileTest")
        # Set profile but clear explicit messages_per_tick so profile value is used
        domain.config["server"]["default_subscription_profile"] = "fast"
        domain.config["server"].pop("messages_per_tick", None)

        class TestHandler(EventHandler, stream_category="$all"):
            pass

        domain.register(TestHandler)

        domain._initialize()

        resolver = ConfigResolver(domain)
        config = resolver.resolve(TestHandler)

        assert (
            config.messages_per_tick
            == PROFILE_DEFAULTS[SubscriptionProfile.FAST]["messages_per_tick"]
        )
        assert (
            config.blocking_timeout_ms
            == PROFILE_DEFAULTS[SubscriptionProfile.FAST]["blocking_timeout_ms"]
        )


class TestConfigResolverHandlerServerConfig:
    def test_applies_handler_specific_server_config(self, test_domain):
        test_domain.config["server"]["subscriptions"]["OrderHandler"] = {
            "profile": "production",
            "messages_per_tick": 200,
        }

        class OrderHandler(EventHandler, part_of=Order):
            pass

        test_domain.register(OrderHandler)

        resolver = ConfigResolver(test_domain)
        config = resolver.resolve(OrderHandler)

        assert config.messages_per_tick == 200

    def test_handler_server_config_overrides_server_defaults(self, test_domain):
        test_domain.config["server"]["messages_per_tick"] = 50
        test_domain.config["server"]["subscriptions"]["OrderHandler"] = {
            "messages_per_tick": 150,
        }

        class OrderHandler(EventHandler, part_of=Order):
            pass

        test_domain.register(OrderHandler)

        resolver = ConfigResolver(test_domain)
        config = resolver.resolve(OrderHandler)

        assert config.messages_per_tick == 150

    def test_different_handlers_get_different_configs(self, test_domain):
        test_domain.config["server"]["subscriptions"]["FastHandler"] = {
            "messages_per_tick": 10,
        }
        test_domain.config["server"]["subscriptions"]["SlowHandler"] = {
            "messages_per_tick": 500,
        }

        class FastHandler(EventHandler, part_of=Order):
            pass

        test_domain.register(FastHandler)

        class SlowHandler(EventHandler, part_of=Order):
            pass

        test_domain.register(SlowHandler)

        resolver = ConfigResolver(test_domain)

        fast_config = resolver.resolve(FastHandler)
        slow_config = resolver.resolve(SlowHandler)

        assert fast_config.messages_per_tick == 10
        assert slow_config.messages_per_tick == 500


class TestConfigResolverHandlerMetaConfig:
    def test_applies_handler_meta_subscription_type(self, test_domain):
        class TestHandler(
            EventHandler,
            part_of=Order,
            subscription_type=SubscriptionType.EVENT_STORE,
        ):
            pass

        test_domain.register(TestHandler)

        resolver = ConfigResolver(test_domain)
        config = resolver.resolve(TestHandler)

        assert config.subscription_type == SubscriptionType.EVENT_STORE

    def test_applies_handler_meta_subscription_config(self, test_domain):
        class TestHandler(
            EventHandler,
            part_of=Order,
            subscription_config={
                "messages_per_tick": 42,
                "max_retries": 7,
            },
        ):
            pass

        test_domain.register(TestHandler)

        resolver = ConfigResolver(test_domain)
        config = resolver.resolve(TestHandler)

        assert config.messages_per_tick == 42
        assert config.max_retries == 7

    def test_handler_meta_source_stream_becomes_origin_stream(self, test_domain):
        class TestHandler(EventHandler, part_of=Order, source_stream="external"):
            pass

        test_domain.register(TestHandler)

        resolver = ConfigResolver(test_domain)
        config = resolver.resolve(TestHandler)

        assert config.origin_stream == "test::external"


class TestConfigResolverPriorityOrder:
    def test_full_priority_chain(self, test_domain):
        test_domain.config["server"]["messages_per_tick"] = 1  # Server default
        test_domain.config["server"]["subscriptions"]["PriorityHandler"] = {
            "messages_per_tick": 2,  # Handler server config
        }

        class PriorityHandler(
            EventHandler,
            part_of=Order,
            subscription_config={"messages_per_tick": 3},
        ):
            pass

        test_domain.register(PriorityHandler)

        resolver = ConfigResolver(test_domain)
        config = resolver.resolve(PriorityHandler)

        # Handler Meta has highest priority
        assert config.messages_per_tick == 3


class TestConfigResolverProfileExpansion:
    @pytest.mark.parametrize(
        "profile, expected",
        [
            (
                SubscriptionProfile.PRODUCTION,
                {
                    "subscription_type": SubscriptionType.STREAM,
                    "messages_per_tick": 100,
                    "enable_dlq": True,
                },
            ),
            (
                SubscriptionProfile.FAST,
                {
                    "subscription_type": SubscriptionType.STREAM,
                    "messages_per_tick": 10,
                    "blocking_timeout_ms": 100,
                },
            ),
            (
                SubscriptionProfile.BATCH,
                {"messages_per_tick": 500, "blocking_timeout_ms": 10000},
            ),
            (
                SubscriptionProfile.DEBUG,
                {"messages_per_tick": 1, "enable_dlq": False},
            ),
            (
                SubscriptionProfile.PROJECTION,
                {
                    "subscription_type": SubscriptionType.EVENT_STORE,
                    "enable_dlq": False,
                },
            ),
        ],
    )
    def test_meta_profile_expansion(self, test_domain, profile, expected):
        target = (
            {"stream_category": "$all"}
            if profile == SubscriptionProfile.PROJECTION
            else {"part_of": Order}
        )

        @test_domain.event_handler(subscription_profile=profile, **target)
        class TestHandler(EventHandler):
            pass

        resolver = ConfigResolver(test_domain)
        config = resolver.resolve(TestHandler)

        for attr, value in expected.items():
            assert getattr(config, attr) == value

    def test_profile_from_server_config_string(self, test_domain):
        test_domain.config["server"]["subscriptions"]["TestHandler"] = {
            "profile": "fast",
        }

        class TestHandler(EventHandler, part_of=Order):
            pass

        test_domain.register(TestHandler)

        resolver = ConfigResolver(test_domain)
        config = resolver.resolve(TestHandler)

        assert (
            config.messages_per_tick
            == PROFILE_DEFAULTS[SubscriptionProfile.FAST]["messages_per_tick"]
        )


class TestConfigResolverProductionWarning:
    @pytest.mark.parametrize(
        "env, subscription_type, expect_warning",
        [
            ("production", SubscriptionType.EVENT_STORE, True),
            ("development", SubscriptionType.EVENT_STORE, False),
            ("production", SubscriptionType.STREAM, False),
        ],
    )
    def test_event_store_warning_only_in_production(
        self, test_domain, monkeypatch, caplog, env, subscription_type, expect_warning
    ):
        monkeypatch.setenv("PROTEAN_ENV", env)
        target = (
            {"stream_category": "$all"}
            if subscription_type == SubscriptionType.EVENT_STORE
            else {"part_of": Order}
        )

        @test_domain.event_handler(subscription_type=subscription_type, **target)
        class TestHandler(EventHandler):
            pass

        resolver = ConfigResolver(test_domain)
        with caplog.at_level(logging.WARNING):
            resolver.resolve(TestHandler)

        warned = any(
            "EventStoreSubscription in production" in record.message
            for record in caplog.records
        )
        assert warned is expect_warning


class TestConfigResolverProductionDetection:
    @pytest.mark.parametrize(
        "env_var", ["PROTEAN_ENV", "PYTHON_ENV", "ENV", "ENVIRONMENT"]
    )
    def test_detects_production_from_various_env_vars(self, monkeypatch, env_var):
        monkeypatch.setenv(env_var, "production")
        assert ConfigResolver._is_production_environment() is True

    @pytest.mark.parametrize("value", ["production", "prod", "prd", "PRODUCTION"])
    def test_detects_production_values(self, monkeypatch, value):
        monkeypatch.setenv("PROTEAN_ENV", value)
        assert ConfigResolver._is_production_environment() is True

    @pytest.mark.parametrize("value", ["development", None])
    def test_non_production_env(self, monkeypatch, value):
        for var in ["PROTEAN_ENV", "PYTHON_ENV", "ENV", "ENVIRONMENT"]:
            monkeypatch.delenv(var, raising=False)
        if value is not None:
            monkeypatch.setenv("PROTEAN_ENV", value)
        assert ConfigResolver._is_production_environment() is False


class TestConfigResolverMergeConfigs:
    def test_merge_overrides_skips_none_and_copies(self, test_domain):
        resolver = ConfigResolver(test_domain)
        base = {"a": 1, "b": 2, "c": 3}
        override = {"a": None, "b": 20, "d": 4}

        result = resolver._merge_configs(base, override)

        assert result == {"a": 1, "b": 20, "c": 3, "d": 4}
        assert base == {"a": 1, "b": 2, "c": 3}
        assert override == {"a": None, "b": 20, "d": 4}


class TestConfigResolverCommandHandler:
    def test_resolves_command_handler_config(self, test_domain):
        class OrderCommandHandler(
            CommandHandler,
            part_of=Order,
            subscription_profile=SubscriptionProfile.PRODUCTION,
        ):
            pass

        test_domain.register(OrderCommandHandler)

        resolver = ConfigResolver(test_domain)
        config = resolver.resolve(OrderCommandHandler)

        assert config.subscription_type == SubscriptionType.STREAM
        assert config.messages_per_tick == 100

    def test_command_handler_meta_config(self, test_domain):
        class OrderCommandHandler(
            CommandHandler,
            part_of=Order,
            subscription_config={"messages_per_tick": 75},
        ):
            pass

        test_domain.register(OrderCommandHandler)

        resolver = ConfigResolver(test_domain)
        config = resolver.resolve(OrderCommandHandler)

        assert config.messages_per_tick == 75


class TestConfigResolverHandlerWithNoMeta:
    def test_get_handler_meta_config_returns_empty_for_no_meta(self, test_domain):
        class NoMetaHandler:
            pass

        resolver = ConfigResolver(test_domain)
        config = resolver._get_handler_meta_config(NoMetaHandler)

        assert config == {}


class TestConfigResolverUnknownProfileAndType:
    """Unknown profile-name resolution is covered in test_profile_validation.py."""

    def test_resolve_non_string_non_enum_subscription_type_falls_back(
        self, test_domain
    ):
        resolver = ConfigResolver(test_domain)

        result = resolver._resolve_subscription_type(12345)  # type: ignore
        assert result == SubscriptionType.EVENT_STORE


class TestConfigResolverDebugLogging:
    def test_logs_debug_messages_during_resolution(self, test_domain, caplog):
        class TestHandler(EventHandler, part_of=Order):
            pass

        test_domain.register(TestHandler)

        resolver = ConfigResolver(test_domain)
        with caplog.at_level(
            logging.DEBUG, logger="protean.server.subscription.config_resolver"
        ):
            resolver.resolve(TestHandler)

        debug_messages = [
            r.message for r in caplog.records if r.levelno == logging.DEBUG
        ]
        assert any(
            "Resolving subscription configuration" in msg for msg in debug_messages
        )
        assert any("Final resolved configuration" in msg for msg in debug_messages)


class TestConfigResolverCustomProfiles:
    @pytest.mark.parametrize(
        "named_at",
        [
            "default_subscription_profile",
            "default_subscription_profile_other_case",
            "handler_server_config",
            "handler_meta",
        ],
    )
    def test_custom_profile_resolves_wherever_named(self, test_domain, named_at):
        """Registration lowercases the profile name, so any case finds it."""
        test_domain.config["server"]["profiles"]["myfast"] = {
            "inherits": "fast",
            "messages_per_tick": 25,
        }
        meta = {}
        if named_at.startswith("default_subscription_profile"):
            test_domain.config["server"]["default_subscription_profile"] = (
                "MyFast" if named_at.endswith("other_case") else "myfast"
            )
            # The profile sits at priority 6; clear the priority-5 server-level
            # defaults that would otherwise shadow the fields it should govern.
            test_domain.config["server"].pop("messages_per_tick", None)
            test_domain.config["server"].pop("default_subscription_type", None)
            test_domain.config["server"]["stream_subscription"] = {}
        elif named_at == "handler_server_config":
            test_domain.config["server"]["subscriptions"]["ProfHandler"] = {
                "profile": "myfast",
            }
        else:
            meta = {"subscription_profile": "myfast"}

        @test_domain.event_handler(part_of=Order, **meta)
        class ProfHandler(EventHandler):
            pass

        config = ConfigResolver(test_domain).resolve(ProfHandler)

        fast = PROFILE_DEFAULTS[SubscriptionProfile.FAST]
        assert config.messages_per_tick == 25
        assert config.subscription_type == fast["subscription_type"]
        assert config.blocking_timeout_ms == fast["blocking_timeout_ms"]
        assert config.max_retries == fast["max_retries"]

    def test_same_level_override_beats_custom_profile_defaults(self, test_domain):
        test_domain.config["server"]["profiles"]["myfast"] = {
            "inherits": "fast",
            "messages_per_tick": 25,
        }
        test_domain.config["server"]["subscriptions"]["OverrideHandler"] = {
            "profile": "myfast",
            "messages_per_tick": 77,
        }

        class OverrideHandler(EventHandler, part_of=Order):
            pass

        test_domain.register(OverrideHandler)

        config = ConfigResolver(test_domain).resolve(OverrideHandler)

        assert config.messages_per_tick == 77
        # The fast profile sets max_retries to 2. The server default at priority 5
        # is 3. The resolver returns 2 only when it expands the custom profile.
        fast = PROFILE_DEFAULTS[SubscriptionProfile.FAST]
        assert config.max_retries == fast["max_retries"] == 2

    def test_higher_level_custom_profile_beats_lower_level(self, test_domain):
        test_domain.config["server"]["profiles"]["lowprof"] = {
            "inherits": "fast",
            "messages_per_tick": 11,
        }
        test_domain.config["server"]["profiles"]["highprof"] = {
            "inherits": "batch",
            "messages_per_tick": 88,
        }
        test_domain.config["server"]["subscriptions"]["HighHandler"] = {
            "profile": "lowprof",
        }

        class HighHandler(EventHandler, part_of=Order, subscription_profile="highprof"):
            pass

        test_domain.register(HighHandler)

        config = ConfigResolver(test_domain).resolve(HighHandler)

        # The fast and batch profiles set different max_retries and
        # blocking_timeout_ms values. These two fields show which profile applied.
        fast = PROFILE_DEFAULTS[SubscriptionProfile.FAST]
        batch = PROFILE_DEFAULTS[SubscriptionProfile.BATCH]
        assert config.messages_per_tick == 88
        assert config.max_retries == batch["max_retries"]
        assert config.blocking_timeout_ms == batch["blocking_timeout_ms"]
        assert config.max_retries != fast["max_retries"]
        assert config.blocking_timeout_ms != fast["blocking_timeout_ms"]

    def test_custom_profile_with_event_store_type(self, test_domain):
        test_domain.config["server"]["profiles"]["myproj"] = {
            "inherits": "projection",
            "subscription_type": "event_store",
            "position_update_interval": 3,
        }
        test_domain.config["server"]["default_subscription_profile"] = "myproj"
        # Clear the priority-5 event-store defaults so the priority-6 profile's
        # position_update_interval is what surfaces.
        test_domain.config["server"].pop("default_subscription_type", None)
        test_domain.config["server"]["event_store_subscription"] = {}

        class ProjHandler(EventHandler, part_of=Order):
            pass

        test_domain.register(ProjHandler)

        config = ConfigResolver(test_domain).resolve(ProjHandler)

        # subscription_type given as a string in the profile resolves to the enum.
        assert config.subscription_type == SubscriptionType.EVENT_STORE
        assert config.position_update_interval == 3

    def test_undefined_profile_name_raises(self, test_domain):
        test_domain.config["server"]["default_subscription_profile"] = "ghost"

        class GhostHandler(EventHandler, part_of=Order):
            pass

        test_domain.register(GhostHandler)

        with pytest.raises(ConfigurationError):
            ConfigResolver(test_domain).resolve(GhostHandler)

    def test_invalid_profiles_section_fails_fast_on_resolve(self, test_domain):
        test_domain.config["server"]["profiles"]["production"] = {
            "messages_per_tick": 1,
        }

        class NoProfileHandler(EventHandler, part_of=Order):
            pass

        test_domain.register(NoProfileHandler)

        with pytest.raises(ConfigurationError):
            ConfigResolver(test_domain).resolve(NoProfileHandler)

    def test_builtin_profile_unchanged_when_profiles_absent(self, test_domain):
        test_domain.config["server"]["default_subscription_profile"] = "batch"
        test_domain.config["server"].pop("messages_per_tick", None)

        class BatchHandler(EventHandler, part_of=Order):
            pass

        test_domain.register(BatchHandler)

        config = ConfigResolver(test_domain).resolve(BatchHandler)

        assert (
            config.messages_per_tick
            == PROFILE_DEFAULTS[SubscriptionProfile.BATCH]["messages_per_tick"]
        )

    def test_custom_event_store_profile_dlq_is_sanitized(self, test_domain):
        """The resolver turns enable_dlq off before it builds the config.

        Without that step, SubscriptionConfig.validate would reject enable_dlq=True
        on an event_store subscription.
        """
        test_domain.config["server"]["profiles"]["dlqproj"] = {
            "inherits": "projection",
            "subscription_type": "event_store",
            "enable_dlq": True,
        }
        test_domain.config["server"]["default_subscription_profile"] = "dlqproj"
        test_domain.config["server"].pop("default_subscription_type", None)
        test_domain.config["server"]["stream_subscription"] = {}

        class DlqProjHandler(EventHandler, part_of=Order):
            pass

        test_domain.register(DlqProjHandler)

        config = ConfigResolver(test_domain).resolve(DlqProjHandler)

        assert config.subscription_type == SubscriptionType.EVENT_STORE
        assert config.enable_dlq is False


class TestUnknownSubscriptionKeysAreDropped:
    """A key that is not a SubscriptionConfig field never reaches its constructor.

    A key removed from SubscriptionConfig can stay in a project's domain.toml or
    in a handler's subscription_config; resolution ignores it instead of raising
    TypeError.
    """

    def test_server_and_handler_level_unknown_keys_are_ignored(self, test_domain):
        test_domain.config["server"]["default_subscription_type"] = "stream"
        test_domain.config["server"]["stream_subscription"]["obsolete_option"] = 5
        test_domain.config["server"]["subscriptions"]["LegacyHandler"] = {
            "obsolete_option": 5,
            "messages_per_tick": 7,
        }

        class LegacyHandler(
            EventHandler,
            part_of=Order,
            subscription_config={"obsolete_option": 5},
        ):
            pass

        test_domain.register(LegacyHandler)

        config = ConfigResolver(test_domain).resolve(LegacyHandler)

        # Reaching this line is the proof: an unknown key passed through to
        # SubscriptionConfig would have raised TypeError in resolve().
        assert config.messages_per_tick == 7
        assert "obsolete_option" not in config.to_dict()
