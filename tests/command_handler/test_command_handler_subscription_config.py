from protean import Aggregate, CommandHandler
from protean.fields import Identifier, String
from protean.server.subscription.profiles import (
    SubscriptionProfile,
    SubscriptionType,
)


class Order(Aggregate):
    order_id: Identifier(identifier=True)
    customer_name: String()


class OrderCommandHandler(CommandHandler, part_of=Order):
    pass


class OrderCommandHandlerWithStreamSubscription(
    CommandHandler,
    part_of=Order,
    subscription_type=SubscriptionType.STREAM,
):
    pass


class OrderCommandHandlerWithEventStoreSubscription(
    CommandHandler,
    part_of=Order,
    subscription_type=SubscriptionType.EVENT_STORE,
):
    pass


class OrderCommandHandlerWithProductionProfile(
    CommandHandler,
    part_of=Order,
    subscription_profile=SubscriptionProfile.PRODUCTION,
):
    pass


class FastCommandHandler(
    CommandHandler,
    part_of=Order,
    subscription_profile=SubscriptionProfile.FAST,
):
    pass


class BatchCommandHandler(
    CommandHandler,
    part_of=Order,
    subscription_profile=SubscriptionProfile.BATCH,
):
    pass


class DebugCommandHandler(
    CommandHandler,
    part_of=Order,
    subscription_profile=SubscriptionProfile.DEBUG,
):
    pass


class OrderCommandHandlerWithTickConfig(
    CommandHandler,
    part_of=Order,
    subscription_config={"messages_per_tick": 50, "max_retries": 5},
):
    pass


class OrderCommandHandlerWithRetryDelayConfig(
    CommandHandler,
    part_of=Order,
    subscription_config={"retry_delay_seconds": 2},
):
    pass


class ConfiguredHandler(
    CommandHandler,
    part_of=Order,
    subscription_config={
        "messages_per_tick": 100,
        "tick_interval": 0,
        "blocking_timeout_ms": 5000,
        "max_retries": 3,
        "retry_delay_seconds": 1,
        "enable_dlq": True,
    },
):
    pass


class OrderCommandHandlerWithAllSubscriptionOptions(
    CommandHandler,
    part_of=Order,
    subscription_type=SubscriptionType.STREAM,
    subscription_profile=SubscriptionProfile.PRODUCTION,
    subscription_config={"messages_per_tick": 100},
):
    pass


class BaseOrderCommandHandler(
    CommandHandler,
    part_of=Order,
    subscription_profile=SubscriptionProfile.PRODUCTION,
):
    pass


class DerivedOrderCommandHandler(CommandHandler, part_of=Order):
    pass


class SimpleCommandHandler(CommandHandler, part_of=Order):
    pass


class PartialHandler(
    CommandHandler,
    part_of=Order,
    subscription_profile=SubscriptionProfile.FAST,
):
    pass


class TestCommandHandlerSubscriptionDefaults:
    def test_default_subscription_type_is_none(self, test_domain):
        test_domain.register(OrderCommandHandler)

        assert OrderCommandHandler.meta_.subscription_type is None

    def test_default_subscription_profile_is_none(self, test_domain):
        test_domain.register(OrderCommandHandler)

        assert OrderCommandHandler.meta_.subscription_profile is None

    def test_default_subscription_config_is_empty_dict(self, test_domain):
        test_domain.register(OrderCommandHandler)

        assert OrderCommandHandler.meta_.subscription_config == {}


class TestCommandHandlerSubscriptionTypeOption:
    def test_subscription_type_stream_via_class_keyword(self, test_domain):
        test_domain.register(OrderCommandHandlerWithStreamSubscription)

        assert (
            OrderCommandHandlerWithStreamSubscription.meta_.subscription_type
            == SubscriptionType.STREAM
        )

    def test_subscription_type_event_store_via_class_keyword(self, test_domain):
        test_domain.register(OrderCommandHandlerWithEventStoreSubscription)

        assert (
            OrderCommandHandlerWithEventStoreSubscription.meta_.subscription_type
            == SubscriptionType.EVENT_STORE
        )

    def test_subscription_type_kept_on_registration(self, test_domain):
        """A `subscription_type` class keyword stays on the handler after `register()`."""
        test_domain.register(OrderCommandHandlerWithStreamSubscription)
        assert (
            OrderCommandHandlerWithStreamSubscription.meta_.subscription_type
            == SubscriptionType.STREAM
        )


class TestCommandHandlerSubscriptionProfileOption:
    def test_subscription_profile_production(self, test_domain):
        test_domain.register(OrderCommandHandlerWithProductionProfile)

        assert (
            OrderCommandHandlerWithProductionProfile.meta_.subscription_profile
            == SubscriptionProfile.PRODUCTION
        )

    def test_subscription_profile_fast(self, test_domain):
        test_domain.register(FastCommandHandler)

        assert FastCommandHandler.meta_.subscription_profile == SubscriptionProfile.FAST

    def test_subscription_profile_batch(self, test_domain):
        test_domain.register(BatchCommandHandler)

        assert (
            BatchCommandHandler.meta_.subscription_profile == SubscriptionProfile.BATCH
        )

    def test_subscription_profile_debug(self, test_domain):
        test_domain.register(DebugCommandHandler)

        assert (
            DebugCommandHandler.meta_.subscription_profile == SubscriptionProfile.DEBUG
        )

    def test_subscription_profile_kept_on_registration(self, test_domain):
        """A `subscription_profile` class keyword stays on the handler after `register()`."""
        test_domain.register(FastCommandHandler)
        assert FastCommandHandler.meta_.subscription_profile == SubscriptionProfile.FAST


class TestCommandHandlerSubscriptionConfigOption:
    def test_subscription_config_via_class_keyword(self, test_domain):
        test_domain.register(OrderCommandHandlerWithTickConfig)

        assert OrderCommandHandlerWithTickConfig.meta_.subscription_config == {
            "messages_per_tick": 50,
            "max_retries": 5,
        }

    def test_subscription_config_kept_on_registration(self, test_domain):
        """A `subscription_config` class keyword stays on the handler after `register()`."""
        test_domain.register(OrderCommandHandlerWithRetryDelayConfig)
        assert OrderCommandHandlerWithRetryDelayConfig.meta_.subscription_config == {
            "retry_delay_seconds": 2
        }

    def test_subscription_config_with_various_options(self, test_domain):
        test_domain.register(ConfiguredHandler)

        config = ConfiguredHandler.meta_.subscription_config
        assert config["messages_per_tick"] == 100
        assert config["tick_interval"] == 0
        assert config["blocking_timeout_ms"] == 5000
        assert config["max_retries"] == 3
        assert config["retry_delay_seconds"] == 1
        assert config["enable_dlq"] is True


class TestCommandHandlerCombinedSubscriptionOptions:
    def test_all_subscription_options_together(self, test_domain):
        test_domain.register(OrderCommandHandlerWithAllSubscriptionOptions)

        meta = OrderCommandHandlerWithAllSubscriptionOptions.meta_
        assert meta.subscription_type == SubscriptionType.STREAM
        assert meta.subscription_profile == SubscriptionProfile.PRODUCTION
        assert meta.subscription_config == {"messages_per_tick": 100}

    def test_subscription_options_with_derived_stream_category(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderCommandHandlerWithProductionProfile)

        assert (
            OrderCommandHandlerWithProductionProfile.meta_.stream_category
            == f"{Order.meta_.stream_category}:command"
        )
        assert (
            OrderCommandHandlerWithProductionProfile.meta_.subscription_profile
            == SubscriptionProfile.PRODUCTION
        )


class TestCommandHandlerSubscriptionInheritance:
    def test_subscription_options_not_inherited_by_subclass(self, test_domain):
        """Subscription options are not automatically inherited by subclasses."""
        test_domain.register(BaseOrderCommandHandler)
        test_domain.register(DerivedOrderCommandHandler)

        assert (
            BaseOrderCommandHandler.meta_.subscription_profile
            == SubscriptionProfile.PRODUCTION
        )
        assert DerivedOrderCommandHandler.meta_.subscription_profile is None


class TestCommandHandlerMissingSubscriptionOptions:
    def test_command_handler_without_subscription_options(self, test_domain):
        test_domain.register(SimpleCommandHandler)

        assert SimpleCommandHandler.meta_.subscription_type is None
        assert SimpleCommandHandler.meta_.subscription_profile is None
        assert SimpleCommandHandler.meta_.subscription_config == {}

    def test_command_handler_with_partial_options(self, test_domain):
        test_domain.register(PartialHandler)

        assert PartialHandler.meta_.subscription_type is None
        assert PartialHandler.meta_.subscription_profile == SubscriptionProfile.FAST
        assert PartialHandler.meta_.subscription_config == {}
