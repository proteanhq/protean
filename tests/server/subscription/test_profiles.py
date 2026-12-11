import dataclasses
import inspect

import pytest

from protean.exceptions import ConfigurationError
from protean.server.subscription.profiles import (
    DEFAULT_CONFIG,
    PROFILE_DEFAULTS,
    SubscriptionConfig,
    SubscriptionProfile,
    SubscriptionType,
    build_profile_registry,
)
from protean.server.subscription.stream_subscription import StreamSubscription


class TestSubscriptionTypeEnum:
    def test_subscription_type_members(self):
        assert {t.value: t for t in SubscriptionType} == {
            "stream": SubscriptionType.STREAM,
            "event_store": SubscriptionType.EVENT_STORE,
        }
        assert SubscriptionType("stream") == SubscriptionType.STREAM
        assert SubscriptionType("event_store") == SubscriptionType.EVENT_STORE


class TestSubscriptionProfileEnum:
    def test_subscription_profile_members(self):
        expected = {
            "production": SubscriptionProfile.PRODUCTION,
            "fast": SubscriptionProfile.FAST,
            "batch": SubscriptionProfile.BATCH,
            "debug": SubscriptionProfile.DEBUG,
            "projection": SubscriptionProfile.PROJECTION,
        }
        assert {p.value: p for p in SubscriptionProfile} == expected
        for value, member in expected.items():
            assert SubscriptionProfile(value) == member


PROFILE_EXPECTATIONS = [
    (
        SubscriptionProfile.PRODUCTION,
        {
            "subscription_type": SubscriptionType.STREAM,
            "messages_per_tick": 100,
            "blocking_timeout_ms": 5000,
            "max_retries": 3,
            "enable_dlq": True,
        },
    ),
    (
        SubscriptionProfile.FAST,
        {
            "subscription_type": SubscriptionType.STREAM,
            "messages_per_tick": 10,
            "blocking_timeout_ms": 100,
            "retry_delay_seconds": 0,
        },
    ),
    (
        SubscriptionProfile.BATCH,
        {
            "subscription_type": SubscriptionType.STREAM,
            "messages_per_tick": 500,
            "blocking_timeout_ms": 10000,
            "max_retries": 5,
        },
    ),
    (
        SubscriptionProfile.DEBUG,
        {
            "subscription_type": SubscriptionType.STREAM,
            "messages_per_tick": 1,
            "tick_interval": 1,
            "enable_dlq": False,
        },
    ),
    (
        SubscriptionProfile.PROJECTION,
        {
            "subscription_type": SubscriptionType.EVENT_STORE,
            "enable_dlq": False,
        },
    ),
]


class TestProfileDefaults:
    def test_all_profiles_have_defaults(self):
        for profile in SubscriptionProfile:
            assert profile in PROFILE_DEFAULTS

    @pytest.mark.parametrize("profile, expected", PROFILE_EXPECTATIONS)
    def test_profile_defaults(self, profile, expected):
        defaults = PROFILE_DEFAULTS[profile]
        for key, value in expected.items():
            assert defaults[key] == value


class TestSubscriptionConfigCreation:
    @pytest.mark.parametrize(
        "kwargs, expected",
        [
            (
                {},
                {
                    "subscription_type": SubscriptionType.STREAM,
                    "messages_per_tick": DEFAULT_CONFIG["messages_per_tick"],
                    "tick_interval": DEFAULT_CONFIG["tick_interval"],
                },
            ),
            (
                {
                    "subscription_type": SubscriptionType.STREAM,
                    "messages_per_tick": 50,
                    "blocking_timeout_ms": 2000,
                    "enable_dlq": False,
                },
                None,
            ),
            (
                {
                    "subscription_type": SubscriptionType.EVENT_STORE,
                    "enable_dlq": False,
                },
                None,
            ),
            ({"tick_interval": 0}, None),
            ({"blocking_timeout_ms": 1}, None),
            ({"max_retries": 0}, None),
        ],
        ids=[
            "defaults",
            "explicit_values",
            "event_store_without_dlq",
            "zero_tick_interval",
            "smallest_blocking_timeout",
            "zero_max_retries",
        ],
    )
    def test_config_creation(self, kwargs, expected):
        config = SubscriptionConfig(**kwargs)
        for key, value in (expected or kwargs).items():
            assert getattr(config, key) == value


class TestSubscriptionConfigFromProfile:
    @pytest.mark.parametrize("profile, expected", PROFILE_EXPECTATIONS)
    def test_from_profile_loads_defaults(self, profile, expected):
        config = SubscriptionConfig.from_profile(profile)
        for key, value in expected.items():
            assert getattr(config, key) == value

    @pytest.mark.parametrize(
        "overrides",
        [
            {"messages_per_tick": 50},
            {"messages_per_tick": 25, "max_retries": 5, "enable_dlq": False},
        ],
        ids=["single", "multiple"],
    )
    def test_profile_with_overrides(self, overrides):
        config = SubscriptionConfig.from_profile(
            SubscriptionProfile.PRODUCTION, **overrides
        )
        production = PROFILE_DEFAULTS[SubscriptionProfile.PRODUCTION]
        for key in ("messages_per_tick", "blocking_timeout_ms", "max_retries"):
            assert getattr(config, key) == overrides.get(key, production[key])
        assert config.enable_dlq is overrides.get("enable_dlq", True)

    def test_profile_override_subscription_type(self):
        config = SubscriptionConfig.from_profile(
            SubscriptionProfile.PRODUCTION,
            subscription_type=SubscriptionType.EVENT_STORE,
            enable_dlq=False,  # Must disable DLQ for EVENT_STORE
        )
        assert config.subscription_type == SubscriptionType.EVENT_STORE


class TestSubscriptionConfigFromDict:
    def test_from_empty_dict(self):
        config = SubscriptionConfig.from_dict({})
        assert config.subscription_type == DEFAULT_CONFIG["subscription_type"]
        assert config.messages_per_tick == DEFAULT_CONFIG["messages_per_tick"]

    @pytest.mark.parametrize("name", ["production", "PRODUCTION", "Production"])
    def test_from_dict_with_profile_name_in_any_case(self, name):
        config = SubscriptionConfig.from_dict({"profile": name})
        assert config.messages_per_tick == 100
        assert config.blocking_timeout_ms == 5000

    def test_from_dict_with_profile_and_overrides(self):
        config = SubscriptionConfig.from_dict(
            {
                "profile": "production",
                "messages_per_tick": 50,
                "max_retries": 10,
            }
        )
        assert config.messages_per_tick == 50
        assert config.max_retries == 10
        prod_defaults = PROFILE_DEFAULTS[SubscriptionProfile.PRODUCTION]
        assert config.blocking_timeout_ms == prod_defaults["blocking_timeout_ms"]
        assert config.enable_dlq == prod_defaults["enable_dlq"]

    @pytest.mark.parametrize(
        "value, extra, expected",
        [
            ("stream", {"messages_per_tick": 20}, SubscriptionType.STREAM),
            ("STREAM", {}, SubscriptionType.STREAM),
            (
                SubscriptionType.EVENT_STORE,
                {"enable_dlq": False},
                SubscriptionType.EVENT_STORE,
            ),
        ],
        ids=["string", "upper_case_string", "enum"],
    )
    def test_from_dict_with_subscription_type(self, value, extra, expected):
        config = SubscriptionConfig.from_dict({"subscription_type": value, **extra})
        assert config.subscription_type == expected
        for key, extra_value in extra.items():
            assert getattr(config, key) == extra_value

    def test_from_dict_with_all_options(self):
        config = SubscriptionConfig.from_dict(
            {
                "subscription_type": "stream",
                "messages_per_tick": 75,
                "tick_interval": 2,
                "blocking_timeout_ms": 3000,
                "max_retries": 4,
                "retry_delay_seconds": 2,
                "enable_dlq": True,
                "position_update_interval": 20,
                "origin_stream": "test-stream",
            }
        )
        assert config.subscription_type == SubscriptionType.STREAM
        assert config.messages_per_tick == 75
        assert config.tick_interval == 2
        assert config.blocking_timeout_ms == 3000
        assert config.max_retries == 4
        assert config.retry_delay_seconds == 2
        assert config.enable_dlq is True
        assert config.position_update_interval == 20
        assert config.origin_stream == "test-stream"

    def test_from_dict_type_coercion(self):
        config = SubscriptionConfig.from_dict({"messages_per_tick": 50.0})
        assert config.messages_per_tick == 50
        assert isinstance(config.messages_per_tick, int)

        assert SubscriptionConfig.from_dict({"enable_dlq": 1}).enable_dlq is True
        assert SubscriptionConfig.from_dict({"enable_dlq": 0}).enable_dlq is False

    def test_from_dict_does_not_modify_original(self):
        original = {"profile": "production", "messages_per_tick": 50}
        original_copy = dict(original)
        SubscriptionConfig.from_dict(original)
        assert original == original_copy

    def test_from_dict_ignores_unknown_keys(self):
        config = SubscriptionConfig.from_dict(
            {"messages_per_tick": 7, "not_a_field": "x"}
        )
        assert config.messages_per_tick == 7
        assert not hasattr(config, "not_a_field")


class TestSubscriptionConfigValidation:
    @pytest.mark.parametrize(
        "kwargs, message",
        [
            (
                {"subscription_type": SubscriptionType.EVENT_STORE, "enable_dlq": True},
                "enable_dlq is not supported for EVENT_STORE",
            ),
            ({"messages_per_tick": -1}, "messages_per_tick must be positive"),
            ({"messages_per_tick": 0}, "messages_per_tick must be positive"),
            ({"tick_interval": -1}, "tick_interval must be non-negative"),
            ({"blocking_timeout_ms": 0}, "blocking_timeout_ms must be positive"),
            ({"blocking_timeout_ms": -1}, "blocking_timeout_ms must be positive"),
            ({"max_retries": -1}, "max_retries must be non-negative"),
            ({"retry_delay_seconds": -1}, "retry_delay_seconds must be non-negative"),
            (
                {
                    "subscription_type": SubscriptionType.EVENT_STORE,
                    "enable_dlq": False,
                    "position_update_interval": -1,
                },
                "position_update_interval must be positive",
            ),
            (
                {
                    "subscription_type": SubscriptionType.EVENT_STORE,
                    "enable_dlq": False,
                    "position_update_interval": 0,
                },
                "position_update_interval must be positive",
            ),
        ],
        ids=[
            "event_store_with_dlq",
            "negative_messages_per_tick",
            "zero_messages_per_tick",
            "negative_tick_interval",
            "zero_blocking_timeout",
            "negative_blocking_timeout",
            "negative_max_retries",
            "negative_retry_delay",
            "negative_position_update_interval",
            "zero_position_update_interval",
        ],
    )
    def test_invalid_value_raises_error(self, kwargs, message):
        with pytest.raises(ConfigurationError) as exc_info:
            SubscriptionConfig(**kwargs)
        assert message in str(exc_info.value)

    @pytest.mark.parametrize(
        "config, message",
        [
            ({"profile": "unknown"}, "Unknown subscription profile"),
            ({"subscription_type": "unknown"}, "Unknown subscription type"),
        ],
        ids=["profile", "subscription_type"],
    )
    def test_unknown_name_in_dict_raises_error(self, config, message):
        with pytest.raises(ConfigurationError) as exc_info:
            SubscriptionConfig.from_dict(config)
        assert message in str(exc_info.value)

    @pytest.mark.parametrize(
        "resolver, message",
        [
            (
                SubscriptionConfig._resolve_profile,
                "Profile must be a string or SubscriptionProfile",
            ),
            (
                SubscriptionConfig._resolve_subscription_type,
                "Subscription type must be a string or SubscriptionType",
            ),
        ],
        ids=["profile", "subscription_type"],
    )
    def test_value_of_wrong_type_raises_error(self, resolver, message):
        with pytest.raises(ConfigurationError) as exc_info:
            resolver(123)
        assert message in str(exc_info.value)

    def test_from_profile_with_invalid_profile_not_in_defaults(self):
        with pytest.raises(ConfigurationError, match="Unknown subscription profile"):
            SubscriptionConfig.from_profile("nonexistent")  # type: ignore[arg-type]

    def test_resolve_profile_returns_each_enum_variant(self):
        for profile in SubscriptionProfile:
            result = SubscriptionConfig._resolve_profile(profile)
            assert result is profile


class TestSubscriptionConfigToDict:
    def test_to_dict_returns_all_fields(self):
        config = SubscriptionConfig.from_profile(SubscriptionProfile.PRODUCTION)
        result = config.to_dict()

        assert set(result) == {f.name for f in dataclasses.fields(SubscriptionConfig)}
        assert result["subscription_type"] == "stream"

    def test_to_dict_roundtrip(self):
        original = SubscriptionConfig.from_profile(
            SubscriptionProfile.PRODUCTION,
            messages_per_tick=50,
            origin_stream="test-stream",
        )
        dict_repr = original.to_dict()
        recreated = SubscriptionConfig.from_dict(dict_repr)

        assert recreated.subscription_type == original.subscription_type
        assert recreated.messages_per_tick == original.messages_per_tick
        assert recreated.origin_stream == original.origin_stream


ENVIRONMENT_VARIABLES = ["PROTEAN_ENV", "PYTHON_ENV", "ENV", "ENVIRONMENT"]


@pytest.fixture
def clean_environment(monkeypatch):
    for name in ENVIRONMENT_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


class TestProductionEnvironmentDetection:
    @pytest.mark.parametrize(
        "name, value",
        [
            ("PROTEAN_ENV", "production"),
            ("PROTEAN_ENV", "prod"),
            ("PROTEAN_ENV", "PRODUCTION"),
            ("PROTEAN_ENV", "Production"),
            ("PYTHON_ENV", "production"),
            ("ENV", "production"),
            ("ENVIRONMENT", "production"),
        ],
    )
    def test_detects_production(self, clean_environment, name, value):
        clean_environment.setenv(name, value)
        assert SubscriptionConfig._is_production_environment() is True

    @pytest.mark.parametrize("value", ["development", "staging", None])
    def test_non_production_env(self, clean_environment, value):
        if value is not None:
            clean_environment.setenv("PROTEAN_ENV", value)
        assert SubscriptionConfig._is_production_environment() is False


class TestEventStoreWarning:
    @pytest.mark.parametrize(
        "env, kwargs, warns",
        [
            (
                "production",
                {
                    "subscription_type": SubscriptionType.EVENT_STORE,
                    "enable_dlq": False,
                },
                True,
            ),
            (
                "development",
                {
                    "subscription_type": SubscriptionType.EVENT_STORE,
                    "enable_dlq": False,
                },
                False,
            ),
            ("production", {"subscription_type": SubscriptionType.STREAM}, False),
        ],
        ids=["event_store_in_production", "event_store_in_development", "stream"],
    )
    def test_event_store_warning(self, clean_environment, caplog, env, kwargs, warns):
        clean_environment.setenv("PROTEAN_ENV", env)
        SubscriptionConfig(**kwargs)

        warned = "EventStoreSubscription is being used in production" in caplog.text
        assert warned is warns


class TestBuildProfileRegistry:
    def test_custom_profile_inherits_builtin_and_overrides(self):
        registry = build_profile_registry(
            {"myfast": {"inherits": "fast", "messages_per_tick": 25}}
        )

        fast = PROFILE_DEFAULTS[SubscriptionProfile.FAST]
        assert registry["myfast"]["messages_per_tick"] == 25
        # The rest of fast's defaults carry through unchanged.
        assert registry["myfast"]["blocking_timeout_ms"] == fast["blocking_timeout_ms"]
        assert registry["myfast"]["max_retries"] == fast["max_retries"]
        assert registry["myfast"]["retry_delay_seconds"] == fast["retry_delay_seconds"]
        assert registry["myfast"]["subscription_type"] == fast["subscription_type"]

    def test_custom_profile_without_inherits_bases_on_default_config(self):
        registry = build_profile_registry({"custom": {"max_retries": 9}})

        assert registry["custom"]["max_retries"] == 9
        # Every other field comes from DEFAULT_CONFIG.
        assert (
            registry["custom"]["messages_per_tick"]
            == DEFAULT_CONFIG["messages_per_tick"]
        )
        assert (
            registry["custom"]["blocking_timeout_ms"]
            == DEFAULT_CONFIG["blocking_timeout_ms"]
        )

    def test_custom_profile_name_is_case_normalized(self):
        registry = build_profile_registry({"MyFast": {"inherits": "fast"}})

        assert "myfast" in registry
        assert "MyFast" not in registry

    @pytest.mark.parametrize(
        "custom_profiles, named",
        [
            ({"production": {"messages_per_tick": 1}}, "production"),
            ({"Production": {"messages_per_tick": 1}}, "Production"),
            ({"loopy": {"inherits": "loopy"}}, "loopy"),
            ({"base": {"max_retries": 1}, "child": {"inherits": "base"}}, "base"),
            ({"orphan": {"inherits": "nonexistent"}}, "nonexistent"),
            ({"weird": "not-a-dict"}, "weird"),
            ({"bad": {"not_a_field": 1}}, "not_a_field"),
            ({"d": {"dlq_retention_hours": 1}}, "dlq_retention_hours"),
            ({"d": {"dlq_alert_threshold": 1}}, "dlq_alert_threshold"),
            ({"arr": {"inherits": ["fast"]}}, "arr"),
            ({"tbl": {"inherits": {"name": "fast"}}}, "tbl"),
            ({"weird": {123: "batch"}}, "weird"),
            ({123: {"messages_per_tick": 1}}, "123"),
        ],
        ids=[
            "shadows_builtin",
            "shadows_builtin_in_other_case",
            "inherits_itself",
            "inherits_custom_profile",
            "inherits_unknown_profile",
            "section_not_a_table",
            "unknown_field",
            "dlq_retention_hours_not_a_profile_field",
            "dlq_alert_threshold_not_a_profile_field",
            "inherits_array",
            "inherits_table",
            "non_string_override_key",
            "non_string_profile_name",
        ],
    )
    def test_invalid_custom_profile_raises(self, custom_profiles, named):
        # The profile allow-list leaves out the dlq fields of SubscriptionConfig.
        # build_profile_registry checks each inherits value, override key and
        # profile name for a string first. Hashing or sorting a non-string raises
        # TypeError.
        with pytest.raises(ConfigurationError) as exc:
            build_profile_registry(custom_profiles)

        assert named in str(exc.value)

    def test_building_custom_registry_does_not_mutate_builtin_defaults(self):
        before = {
            profile: dict(defaults) for profile, defaults in PROFILE_DEFAULTS.items()
        }

        registry = build_profile_registry(
            {"myfast": {"inherits": "fast", "messages_per_tick": 999}}
        )
        # Mutating a returned entry must not leak into the shared defaults either.
        registry["fast"]["messages_per_tick"] = -1
        registry["myfast"]["max_retries"] = -1

        for profile, defaults in PROFILE_DEFAULTS.items():
            assert defaults == before[profile]

    def test_custom_profile_subscription_type_stays_string(self):
        registry = build_profile_registry(
            {"es": {"inherits": "projection", "subscription_type": "event_store"}}
        )

        assert registry["es"]["subscription_type"] == "event_store"

    def test_none_override_keeps_inherited_value(self):
        # ConfigResolver skips None values when it merges configs. A None in the
        # registry would leave messages_per_tick at DEFAULT_CONFIG's 10 in place of
        # batch's 500.
        registry = build_profile_registry(
            {"keepy": {"inherits": "batch", "messages_per_tick": None}}
        )

        batch = PROFILE_DEFAULTS[SubscriptionProfile.BATCH]
        assert registry["keepy"]["messages_per_tick"] == batch["messages_per_tick"]
        assert (
            registry["keepy"]["messages_per_tick"]
            != DEFAULT_CONFIG["messages_per_tick"]
        )


# Without the error, the operator never learns that the setting was mis-typed.
# The `priority_lanes` guard makes the same check.
class TestTheProfilesSlotMustBeATable:
    @pytest.mark.parametrize("scalar", [False, 0, "", "x", 3.5, []])
    def test_a_scalar_is_rejected_whether_truthy_or_not(self, scalar):
        with pytest.raises(ConfigurationError, match=r"\[server.profiles\] must be"):
            build_profile_registry(scalar)

    @pytest.mark.parametrize("empty", [None, {}])
    def test_nothing_configured_yields_the_built_ins(self, empty):
        registry = build_profile_registry(empty)

        assert registry
        assert set(registry) == {p.value for p in SubscriptionProfile}
        for profile in SubscriptionProfile:
            assert registry[profile.value] == PROFILE_DEFAULTS[profile]


TUNING_FIELDS = {
    "subscription_type",
    "messages_per_tick",
    "tick_interval",
    "blocking_timeout_ms",
    "max_retries",
    "retry_delay_seconds",
    "enable_dlq",
    "position_update_interval",
    "origin_stream",
    "dlq_retention_hours",
    "dlq_alert_threshold",
    "circuit_breaker_threshold",
    "circuit_breaker_reset_seconds",
}


class TestKeywordSurfaces:
    """A keyword outside these sets raises TypeError when a caller passes it.

    The sets are exact, so a removed setting that comes back fails here.
    """

    def test_subscription_config_fields(self):
        assert {f.name for f in dataclasses.fields(SubscriptionConfig)} == (
            TUNING_FIELDS
        )

    def test_from_profile_parameters(self):
        params = set(inspect.signature(SubscriptionConfig.from_profile).parameters)
        assert params == TUNING_FIELDS | {"profile"}

    def test_stream_subscription_parameters(self):
        params = set(inspect.signature(StreamSubscription.__init__).parameters)
        assert params == {
            "self",
            "engine",
            "stream_category",
            "handler",
            "messages_per_tick",
            "blocking_timeout_ms",
            "max_retries",
            "retry_delay_seconds",
            "enable_dlq",
            "circuit_breaker_threshold",
            "circuit_breaker_reset_seconds",
        }

    def test_an_unknown_keyword_raises_type_error(self):
        with pytest.raises(TypeError):
            SubscriptionConfig(obsolete_option=1)  # type: ignore[call-arg]
