from protean import Aggregate, EventHandler
from protean.fields import Identifier, String
from protean.server.subscription.profiles import (
    SubscriptionProfile,
    SubscriptionType,
)


class Order(Aggregate):
    order_id: Identifier(identifier=True)
    customer_name: String()


class TestEventHandlerSubscriptionDefaults:
    def test_default_subscription_type_is_none(self, test_domain):
        class OrderEventHandler(EventHandler, part_of=Order):
            pass

        test_domain.register(OrderEventHandler)

        assert OrderEventHandler.meta_.subscription_type is None

    def test_default_subscription_profile_is_none(self, test_domain):
        class OrderEventHandler(EventHandler, part_of=Order):
            pass

        test_domain.register(OrderEventHandler)

        assert OrderEventHandler.meta_.subscription_profile is None

    def test_default_subscription_config_is_empty_dict(self, test_domain):
        class OrderEventHandler(EventHandler, part_of=Order):
            pass

        test_domain.register(OrderEventHandler)

        assert OrderEventHandler.meta_.subscription_config == {}


class TestEventHandlerSubscriptionTypeOption:
    def test_subscription_type_stream_via_decorator(self, test_domain):
        class OrderEventHandler(
            EventHandler,
            part_of=Order,
            subscription_type=SubscriptionType.STREAM,
        ):
            pass

        test_domain.register(OrderEventHandler)

        assert OrderEventHandler.meta_.subscription_type == SubscriptionType.STREAM

    def test_subscription_type_event_store_via_decorator(self, test_domain):
        class AllEventsHandler(
            EventHandler,
            stream_category="$all",
            subscription_type=SubscriptionType.EVENT_STORE,
        ):
            pass

        test_domain.register(AllEventsHandler)

        assert AllEventsHandler.meta_.subscription_type == SubscriptionType.EVENT_STORE

    def test_subscription_type_via_register(self, test_domain):
        class OrderEventHandler(
            EventHandler,
            part_of=Order,
            subscription_type=SubscriptionType.STREAM,
        ):
            pass

        test_domain.register(OrderEventHandler)
        assert OrderEventHandler.meta_.subscription_type == SubscriptionType.STREAM


class TestEventHandlerSubscriptionProfileOption:
    def test_subscription_profile_production(self, test_domain):
        class OrderEventHandler(
            EventHandler,
            part_of=Order,
            subscription_profile=SubscriptionProfile.PRODUCTION,
        ):
            pass

        test_domain.register(OrderEventHandler)

        assert (
            OrderEventHandler.meta_.subscription_profile
            == SubscriptionProfile.PRODUCTION
        )

    def test_subscription_profile_fast(self, test_domain):
        class FastOrderHandler(
            EventHandler,
            part_of=Order,
            subscription_profile=SubscriptionProfile.FAST,
        ):
            pass

        test_domain.register(FastOrderHandler)

        assert FastOrderHandler.meta_.subscription_profile == SubscriptionProfile.FAST

    def test_subscription_profile_batch(self, test_domain):
        class BatchOrderHandler(
            EventHandler,
            part_of=Order,
            subscription_profile=SubscriptionProfile.BATCH,
        ):
            pass

        test_domain.register(BatchOrderHandler)

        assert BatchOrderHandler.meta_.subscription_profile == SubscriptionProfile.BATCH

    def test_subscription_profile_debug(self, test_domain):
        class DebugOrderHandler(
            EventHandler,
            part_of=Order,
            subscription_profile=SubscriptionProfile.DEBUG,
        ):
            pass

        test_domain.register(DebugOrderHandler)

        assert DebugOrderHandler.meta_.subscription_profile == SubscriptionProfile.DEBUG

    def test_subscription_profile_projection(self, test_domain):
        class ProjectionBuilder(
            EventHandler,
            stream_category="$all",
            subscription_profile=SubscriptionProfile.PROJECTION,
        ):
            pass

        test_domain.register(ProjectionBuilder)

        assert (
            ProjectionBuilder.meta_.subscription_profile
            == SubscriptionProfile.PROJECTION
        )

    def test_subscription_profile_via_register(self, test_domain):
        class OrderEventHandler(
            EventHandler,
            part_of=Order,
            subscription_profile=SubscriptionProfile.PRODUCTION,
        ):
            pass

        test_domain.register(OrderEventHandler)
        assert (
            OrderEventHandler.meta_.subscription_profile
            == SubscriptionProfile.PRODUCTION
        )


class TestEventHandlerSubscriptionConfigOption:
    def test_subscription_config_via_decorator(self, test_domain):
        class OrderEventHandler(
            EventHandler,
            part_of=Order,
            subscription_config={"messages_per_tick": 50, "max_retries": 5},
        ):
            pass

        test_domain.register(OrderEventHandler)

        assert OrderEventHandler.meta_.subscription_config == {
            "messages_per_tick": 50,
            "max_retries": 5,
        }

    def test_subscription_config_via_register(self, test_domain):
        class OrderEventHandler(
            EventHandler,
            part_of=Order,
            subscription_config={"messages_per_tick": 25},
        ):
            pass

        test_domain.register(OrderEventHandler)
        assert OrderEventHandler.meta_.subscription_config == {"messages_per_tick": 25}

    def test_subscription_config_with_various_options(self, test_domain):
        class ConfiguredHandler(
            EventHandler,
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
        ):
            pass

        test_domain.register(ConfiguredHandler)

        config = ConfiguredHandler.meta_.subscription_config
        assert config["messages_per_tick"] == 100
        assert config["tick_interval"] == 0
        assert config["blocking_timeout_ms"] == 5000
        assert config["max_retries"] == 3
        assert config["retry_delay_seconds"] == 1
        assert config["enable_dlq"] is True
        assert config["position_update_interval"] == 10

    def test_subscription_config_with_origin_stream(self, test_domain):
        class FilteredHandler(
            EventHandler,
            part_of=Order,
            subscription_config={"origin_stream": "inventory"},
        ):
            pass

        test_domain.register(FilteredHandler)

        assert FilteredHandler.meta_.subscription_config["origin_stream"] == "inventory"


class TestEventHandlerCombinedSubscriptionOptions:
    def test_all_subscription_options_together(self, test_domain):
        class OrderEventHandler(
            EventHandler,
            part_of=Order,
            subscription_type=SubscriptionType.STREAM,
            subscription_profile=SubscriptionProfile.PRODUCTION,
            subscription_config={"messages_per_tick": 100, "enable_dlq": True},
        ):
            pass

        test_domain.register(OrderEventHandler)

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
        class CustomStreamHandler(
            EventHandler,
            stream_category="custom::orders",
            subscription_profile=SubscriptionProfile.PROJECTION,
            subscription_type=SubscriptionType.EVENT_STORE,
        ):
            pass

        test_domain.register(CustomStreamHandler)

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

        class OrderHandler(
            EventHandler,
            part_of=Order,
            subscription_profile=SubscriptionProfile.PRODUCTION,
        ):
            pass

        test_domain.register(OrderHandler)

        assert OrderHandler.meta_.stream_category == "test::order"
        assert OrderHandler.meta_.subscription_profile == SubscriptionProfile.PRODUCTION


class TestEventHandlerSubscriptionInheritance:
    """Tests for subscription configuration inheritance behavior."""

    def test_subscription_options_not_inherited_by_subclass(self, test_domain):
        """Subscription options are not automatically inherited by subclasses."""

        class BaseOrderHandler(
            EventHandler,
            part_of=Order,
            subscription_profile=SubscriptionProfile.PRODUCTION,
        ):
            pass

        test_domain.register(BaseOrderHandler)

        class DerivedOrderHandler(EventHandler, part_of=Order):
            pass

        test_domain.register(DerivedOrderHandler)

        assert (
            BaseOrderHandler.meta_.subscription_profile
            == SubscriptionProfile.PRODUCTION
        )
        assert DerivedOrderHandler.meta_.subscription_profile is None


class TestEventHandlerMissingSubscriptionOptions:
    def test_event_handler_without_subscription_options(self, test_domain):
        class SimpleHandler(EventHandler, part_of=Order):
            pass

        test_domain.register(SimpleHandler)

        assert SimpleHandler.meta_.subscription_type is None
        assert SimpleHandler.meta_.subscription_profile is None
        assert SimpleHandler.meta_.subscription_config == {}

    def test_event_handler_with_partial_options(self, test_domain):
        class PartialHandler(
            EventHandler,
            part_of=Order,
            subscription_profile=SubscriptionProfile.FAST,
        ):
            pass

        test_domain.register(PartialHandler)

        assert PartialHandler.meta_.subscription_type is None
        assert PartialHandler.meta_.subscription_profile == SubscriptionProfile.FAST
        assert PartialHandler.meta_.subscription_config == {}
