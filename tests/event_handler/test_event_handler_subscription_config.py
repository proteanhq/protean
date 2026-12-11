from protean.core.aggregate import BaseAggregate
from protean.core.event_handler import BaseEventHandler
from protean.fields import Identifier, String
from protean.server.subscription.profiles import (
    SubscriptionProfile,
    SubscriptionType,
)


class Order(BaseAggregate):
    order_id: Identifier(identifier=True)
    customer_name: String()


class TestEventHandlerSubscriptionDefaults:
    def test_default_subscription_type_is_none(self, test_domain):
        @test_domain.event_handler(part_of=Order)
        class OrderEventHandler(BaseEventHandler):
            pass

        assert OrderEventHandler.meta_.subscription_type is None

    def test_default_subscription_profile_is_none(self, test_domain):
        @test_domain.event_handler(part_of=Order)
        class OrderEventHandler(BaseEventHandler):
            pass

        assert OrderEventHandler.meta_.subscription_profile is None

    def test_default_subscription_config_is_empty_dict(self, test_domain):
        @test_domain.event_handler(part_of=Order)
        class OrderEventHandler(BaseEventHandler):
            pass

        assert OrderEventHandler.meta_.subscription_config == {}


class TestEventHandlerSubscriptionTypeOption:
    def test_subscription_type_stream_via_decorator(self, test_domain):
        @test_domain.event_handler(
            part_of=Order,
            subscription_type=SubscriptionType.STREAM,
        )
        class OrderEventHandler(BaseEventHandler):
            pass

        assert OrderEventHandler.meta_.subscription_type == SubscriptionType.STREAM

    def test_subscription_type_event_store_via_decorator(self, test_domain):
        @test_domain.event_handler(
            stream_category="$all",
            subscription_type=SubscriptionType.EVENT_STORE,
        )
        class AllEventsHandler(BaseEventHandler):
            pass

        assert AllEventsHandler.meta_.subscription_type == SubscriptionType.EVENT_STORE

    def test_subscription_type_via_register(self, test_domain):
        class OrderEventHandler(BaseEventHandler):
            pass

        test_domain.register(
            OrderEventHandler,
            part_of=Order,
            subscription_type=SubscriptionType.STREAM,
        )
        assert OrderEventHandler.meta_.subscription_type == SubscriptionType.STREAM


class TestEventHandlerSubscriptionProfileOption:
    def test_subscription_profile_production(self, test_domain):
        @test_domain.event_handler(
            part_of=Order,
            subscription_profile=SubscriptionProfile.PRODUCTION,
        )
        class OrderEventHandler(BaseEventHandler):
            pass

        assert (
            OrderEventHandler.meta_.subscription_profile
            == SubscriptionProfile.PRODUCTION
        )

    def test_subscription_profile_fast(self, test_domain):
        @test_domain.event_handler(
            part_of=Order,
            subscription_profile=SubscriptionProfile.FAST,
        )
        class FastOrderHandler(BaseEventHandler):
            pass

        assert FastOrderHandler.meta_.subscription_profile == SubscriptionProfile.FAST

    def test_subscription_profile_batch(self, test_domain):
        @test_domain.event_handler(
            part_of=Order,
            subscription_profile=SubscriptionProfile.BATCH,
        )
        class BatchOrderHandler(BaseEventHandler):
            pass

        assert BatchOrderHandler.meta_.subscription_profile == SubscriptionProfile.BATCH

    def test_subscription_profile_debug(self, test_domain):
        @test_domain.event_handler(
            part_of=Order,
            subscription_profile=SubscriptionProfile.DEBUG,
        )
        class DebugOrderHandler(BaseEventHandler):
            pass

        assert DebugOrderHandler.meta_.subscription_profile == SubscriptionProfile.DEBUG

    def test_subscription_profile_projection(self, test_domain):
        @test_domain.event_handler(
            stream_category="$all",
            subscription_profile=SubscriptionProfile.PROJECTION,
        )
        class ProjectionBuilder(BaseEventHandler):
            pass

        assert (
            ProjectionBuilder.meta_.subscription_profile
            == SubscriptionProfile.PROJECTION
        )

    def test_subscription_profile_via_register(self, test_domain):
        class OrderEventHandler(BaseEventHandler):
            pass

        test_domain.register(
            OrderEventHandler,
            part_of=Order,
            subscription_profile=SubscriptionProfile.PRODUCTION,
        )
        assert (
            OrderEventHandler.meta_.subscription_profile
            == SubscriptionProfile.PRODUCTION
        )


class TestEventHandlerSubscriptionConfigOption:
    def test_subscription_config_via_decorator(self, test_domain):
        @test_domain.event_handler(
            part_of=Order,
            subscription_config={"messages_per_tick": 50, "max_retries": 5},
        )
        class OrderEventHandler(BaseEventHandler):
            pass

        assert OrderEventHandler.meta_.subscription_config == {
            "messages_per_tick": 50,
            "max_retries": 5,
        }

    def test_subscription_config_via_register(self, test_domain):
        class OrderEventHandler(BaseEventHandler):
            pass

        test_domain.register(
            OrderEventHandler,
            part_of=Order,
            subscription_config={"messages_per_tick": 25},
        )
        assert OrderEventHandler.meta_.subscription_config == {"messages_per_tick": 25}

    def test_subscription_config_with_various_options(self, test_domain):
        @test_domain.event_handler(
            part_of=Order,
            subscription_config={
                "messages_per_tick": 100,
                "tick_interval": 0,
                "blocking_timeout_ms": 5000,
                "max_retries": 3,
                "retry_delay_seconds": 1,
                "enable_dlq": True,
                "position_update_interval": 10,
            },
        )
        class ConfiguredHandler(BaseEventHandler):
            pass

        config = ConfiguredHandler.meta_.subscription_config
        assert config["messages_per_tick"] == 100
        assert config["tick_interval"] == 0
        assert config["blocking_timeout_ms"] == 5000
        assert config["max_retries"] == 3
        assert config["retry_delay_seconds"] == 1
        assert config["enable_dlq"] is True
        assert config["position_update_interval"] == 10

    def test_subscription_config_with_origin_stream(self, test_domain):
        @test_domain.event_handler(
            part_of=Order,
            subscription_config={"origin_stream": "inventory"},
        )
        class FilteredHandler(BaseEventHandler):
            pass

        assert FilteredHandler.meta_.subscription_config["origin_stream"] == "inventory"


class TestEventHandlerCombinedSubscriptionOptions:
    def test_all_subscription_options_together(self, test_domain):
        @test_domain.event_handler(
            part_of=Order,
            subscription_type=SubscriptionType.STREAM,
            subscription_profile=SubscriptionProfile.PRODUCTION,
            subscription_config={"messages_per_tick": 100, "enable_dlq": True},
        )
        class OrderEventHandler(BaseEventHandler):
            pass

        assert OrderEventHandler.meta_.subscription_type == SubscriptionType.STREAM
        assert (
            OrderEventHandler.meta_.subscription_profile
            == SubscriptionProfile.PRODUCTION
        )
        assert OrderEventHandler.meta_.subscription_config == {
            "messages_per_tick": 100,
            "enable_dlq": True,
        }

    def test_subscription_options_with_explicit_stream_category(self, test_domain):
        @test_domain.event_handler(
            stream_category="custom::orders",
            subscription_profile=SubscriptionProfile.PROJECTION,
            subscription_type=SubscriptionType.EVENT_STORE,
        )
        class CustomStreamHandler(BaseEventHandler):
            pass

        assert CustomStreamHandler.meta_.stream_category == "custom::orders"
        assert (
            CustomStreamHandler.meta_.subscription_profile
            == SubscriptionProfile.PROJECTION
        )
        assert (
            CustomStreamHandler.meta_.subscription_type == SubscriptionType.EVENT_STORE
        )

    def test_subscription_options_with_stream_category_from_part_of(self, test_domain):
        test_domain.register(Order)

        @test_domain.event_handler(
            part_of=Order,
            subscription_profile=SubscriptionProfile.PRODUCTION,
        )
        class OrderHandler(BaseEventHandler):
            pass

        assert OrderHandler.meta_.stream_category == "test::order"
        assert OrderHandler.meta_.subscription_profile == SubscriptionProfile.PRODUCTION


class TestEventHandlerSubscriptionInheritance:
    """Tests for subscription configuration inheritance behavior."""

    def test_subscription_options_not_inherited_by_subclass(self, test_domain):
        """Subscription options are not automatically inherited by subclasses."""

        @test_domain.event_handler(
            part_of=Order,
            subscription_profile=SubscriptionProfile.PRODUCTION,
        )
        class BaseOrderHandler(BaseEventHandler):
            pass

        @test_domain.event_handler(part_of=Order)
        class DerivedOrderHandler(BaseEventHandler):
            pass

        assert (
            BaseOrderHandler.meta_.subscription_profile
            == SubscriptionProfile.PRODUCTION
        )
        assert DerivedOrderHandler.meta_.subscription_profile is None


class TestEventHandlerMissingSubscriptionOptions:
    def test_event_handler_without_subscription_options(self, test_domain):
        @test_domain.event_handler(part_of=Order)
        class SimpleHandler(BaseEventHandler):
            pass

        assert SimpleHandler.meta_.subscription_type is None
        assert SimpleHandler.meta_.subscription_profile is None
        assert SimpleHandler.meta_.subscription_config == {}

    def test_event_handler_with_partial_options(self, test_domain):
        @test_domain.event_handler(
            part_of=Order,
            subscription_profile=SubscriptionProfile.FAST,
        )
        class PartialHandler(BaseEventHandler):
            pass

        assert PartialHandler.meta_.subscription_type is None
        assert PartialHandler.meta_.subscription_profile == SubscriptionProfile.FAST
        assert PartialHandler.meta_.subscription_config == {}
