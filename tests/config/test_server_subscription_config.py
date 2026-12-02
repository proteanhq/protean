import tempfile
from pathlib import Path

import pytest

from protean.domain.config import Config2, _default_config


class TestServerSubscriptionConfigDefaults:
    def test_default_subscription_type_is_event_store(self):
        # The simpler type suits getting started. Production at scale sets `stream`.
        config = _default_config()
        assert config["server"]["default_subscription_type"] == "event_store"

    def test_default_subscription_profile_is_none(self):
        """`None` selects the built-in defaults."""
        config = _default_config()
        assert config["server"]["default_subscription_profile"] is None

    def test_default_messages_per_tick(self):
        config = _default_config()
        assert config["server"]["messages_per_tick"] == 100

    def test_default_tick_interval(self):
        """`0` means pure blocking reads."""
        config = _default_config()
        assert config["server"]["tick_interval"] == 0

    def test_default_stream_subscription_settings(self):
        config = _default_config()
        stream_config = config["server"]["stream_subscription"]
        assert stream_config["blocking_timeout_ms"] == 100
        assert stream_config["max_retries"] == 3
        assert stream_config["retry_delay_seconds"] == 1
        assert stream_config["enable_dlq"] is True

    def test_default_event_store_subscription_settings(self):
        config = _default_config()
        event_store_config = config["server"]["event_store_subscription"]
        assert event_store_config["position_update_interval"] == 10

    def test_default_subscriptions_is_empty_dict(self):
        config = _default_config()
        assert config["server"]["subscriptions"] == {}


class TestSubscriptionConfigFromDict:
    def test_load_custom_default_subscription_type(self):
        config_dict = _default_config()
        config_dict["server"]["default_subscription_type"] = "stream"
        config = Config2.load_from_dict(config_dict)
        assert config["server"]["default_subscription_type"] == "stream"

    def test_load_custom_default_subscription_profile(self):
        config_dict = _default_config()
        config_dict["server"]["default_subscription_profile"] = "production"
        config = Config2.load_from_dict(config_dict)
        assert config["server"]["default_subscription_profile"] == "production"

    def test_load_custom_stream_subscription_settings(self):
        config_dict = _default_config()
        config_dict["server"]["stream_subscription"]["blocking_timeout_ms"] = 5000
        config_dict["server"]["stream_subscription"]["max_retries"] = 5
        config = Config2.load_from_dict(config_dict)
        assert config["server"]["stream_subscription"]["blocking_timeout_ms"] == 5000
        assert config["server"]["stream_subscription"]["max_retries"] == 5

    def test_load_handler_specific_subscriptions(self):
        config_dict = _default_config()
        config_dict["server"]["subscriptions"] = {
            "OrderEventHandler": {
                "profile": "production",
                "stream_category": "order",
            },
            "NotificationHandler": {
                "profile": "fast",
                "messages_per_tick": 200,
            },
        }
        config = Config2.load_from_dict(config_dict)
        assert (
            config["server"]["subscriptions"]["OrderEventHandler"]["profile"]
            == "production"
        )
        assert (
            config["server"]["subscriptions"]["NotificationHandler"][
                "messages_per_tick"
            ]
            == 200
        )


class TestSubscriptionConfigFromToml:
    @pytest.fixture
    def temp_config_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)

    def test_load_subscription_config_from_toml(self, temp_config_dir):
        toml_content = """
[server]
default_subscription_type = "stream"
default_subscription_profile = "production"
messages_per_tick = 50

[server.stream_subscription]
blocking_timeout_ms = 5000
max_retries = 5

[server.subscriptions.OrderEventHandler]
profile = "production"
stream_category = "order"
"""
        config_file = temp_config_dir / "domain.toml"
        config_file.write_text(toml_content)

        config = Config2.load_from_path(str(temp_config_dir))
        assert config["server"]["default_subscription_type"] == "stream"
        assert config["server"]["default_subscription_profile"] == "production"
        assert config["server"]["messages_per_tick"] == 50
        assert config["server"]["stream_subscription"]["blocking_timeout_ms"] == 5000
        assert (
            config["server"]["subscriptions"]["OrderEventHandler"]["profile"]
            == "production"
        )

    def test_load_partial_subscription_config(self, temp_config_dir):
        toml_content = """
[server]
default_subscription_type = "stream"
"""
        config_file = temp_config_dir / "domain.toml"
        config_file.write_text(toml_content)

        config = Config2.load_from_path(str(temp_config_dir))
        assert config["server"]["default_subscription_type"] == "stream"
        assert config["server"]["default_subscription_profile"] is None
        assert config["server"]["messages_per_tick"] == 100

    def test_load_multiple_handler_subscriptions(self, temp_config_dir):
        toml_content = """
[server.subscriptions.OrderEventHandler]
profile = "production"
stream_category = "order"

[server.subscriptions.PaymentHandler]
profile = "fast"
messages_per_tick = 200

[server.subscriptions.AnalyticsProjector]
profile = "projection"
stream_category = "$all"
"""
        config_file = temp_config_dir / "domain.toml"
        config_file.write_text(toml_content)

        config = Config2.load_from_path(str(temp_config_dir))
        subscriptions = config["server"]["subscriptions"]
        assert len(subscriptions) == 3
        assert subscriptions["OrderEventHandler"]["profile"] == "production"
        assert subscriptions["PaymentHandler"]["messages_per_tick"] == 200
        assert subscriptions["AnalyticsProjector"]["stream_category"] == "$all"


class TestSubscriptionConfigValidValues:
    def test_stream_is_valid_subscription_type(self):
        config_dict = _default_config()
        config_dict["server"]["default_subscription_type"] = "stream"
        config = Config2.load_from_dict(config_dict)
        assert config["server"]["default_subscription_type"] == "stream"

    def test_event_store_is_valid_subscription_type(self):
        config_dict = _default_config()
        config_dict["server"]["default_subscription_type"] = "event_store"
        config = Config2.load_from_dict(config_dict)
        assert config["server"]["default_subscription_type"] == "event_store"

    @pytest.mark.parametrize(
        "profile", ["production", "fast", "batch", "debug", "projection"]
    )
    def test_valid_profiles_can_be_set(self, profile):
        config_dict = _default_config()
        config_dict["server"]["default_subscription_profile"] = profile
        config = Config2.load_from_dict(config_dict)
        assert config["server"]["default_subscription_profile"] == profile


class TestHandlerSpecificSubscriptionConfig:
    def test_handler_subscription_with_profile_only(self):
        config_dict = _default_config()
        config_dict["server"]["subscriptions"] = {
            "TestHandler": {"profile": "production"},
        }
        config = Config2.load_from_dict(config_dict)
        assert (
            config["server"]["subscriptions"]["TestHandler"]["profile"] == "production"
        )

    def test_handler_subscription_with_stream_category(self):
        config_dict = _default_config()
        config_dict["server"]["subscriptions"] = {
            "TestHandler": {"stream_category": "custom::stream"},
        }
        config = Config2.load_from_dict(config_dict)
        assert (
            config["server"]["subscriptions"]["TestHandler"]["stream_category"]
            == "custom::stream"
        )

    def test_handler_subscription_with_custom_config_values(self):
        config_dict = _default_config()
        config_dict["server"]["subscriptions"] = {
            "TestHandler": {
                "messages_per_tick": 50,
                "max_retries": 5,
                "retry_delay_seconds": 2,
                "enable_dlq": False,
            },
        }
        config = Config2.load_from_dict(config_dict)
        handler_config = config["server"]["subscriptions"]["TestHandler"]
        assert handler_config["messages_per_tick"] == 50
        assert handler_config["max_retries"] == 5
        assert handler_config["enable_dlq"] is False

    def test_handler_subscription_with_all_options(self):
        config_dict = _default_config()
        config_dict["server"]["subscriptions"] = {
            "OrderEventHandler": {
                "profile": "production",
                "subscription_type": "stream",
                "stream_category": "order",
                "messages_per_tick": 100,
                "max_retries": 5,
            },
        }
        config = Config2.load_from_dict(config_dict)
        handler_config = config["server"]["subscriptions"]["OrderEventHandler"]
        assert handler_config["profile"] == "production"
        assert handler_config["subscription_type"] == "stream"
        assert handler_config["stream_category"] == "order"
        assert handler_config["messages_per_tick"] == 100
