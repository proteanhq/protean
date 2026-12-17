from protean import Aggregate, CommandHandler
from protean.fields import Identifier, String
from protean.server.subscription.profiles import (
    SubscriptionProfile,
    SubscriptionType,
)


class Order(Aggregate):
    order_id: Identifier(identifier=True)
    customer_name: String()


class TestCommandHandlerSubscriptionDefaults:
    def test_default_subscription_type_is_none(self, test_domain):
        class OrderCommandHandler(CommandHandler, part_of=Order):
            pass

        test_domain.register(OrderCommandHandler)

        assert OrderCommandHandler.meta_.subscription_type is None

    def test_default_subscription_profile_is_none(self, test_domain):
        class OrderCommandHandler(CommandHandler, part_of=Order):
            pass

        test_domain.register(OrderCommandHandler)

        assert OrderCommandHandler.meta_.subscription_profile is None

    def test_default_subscription_config_is_empty_dict(self, test_domain):
        class OrderCommandHandler(CommandHandler, part_of=Order):
            pass

        test_domain.register(OrderCommandHandler)

        assert OrderCommandHandler.meta_.subscription_config == {}


class TestCommandHandlerSubscriptionTypeOption:
    def test_subscription_type_stream_via_decorator(self, test_domain):
        class OrderCommandHandler(
            CommandHandler,
            part_of=Order,
            subscription_type=SubscriptionType.STREAM,
        ):
            pass

        test_domain.register(OrderCommandHandler)

        assert OrderCommandHandler.meta_.subscription_type == SubscriptionType.STREAM

    def test_subscription_type_event_store_via_decorator(self, test_domain):
        class OrderCommandHandler(
            CommandHandler,
            part_of=Order,
            subscription_type=SubscriptionType.EVENT_STORE,
        ):
            pass

        test_domain.register(OrderCommandHandler)

        assert (
            OrderCommandHandler.meta_.subscription_type == SubscriptionType.EVENT_STORE
        )

    def test_subscription_type_via_register(self, test_domain):
        class OrderCommandHandler(
            CommandHandler,
            part_of=Order,
            subscription_type=SubscriptionType.STREAM,
        ):
            pass

        test_domain.register(OrderCommandHandler)
        assert OrderCommandHandler.meta_.subscription_type == SubscriptionType.STREAM


class TestCommandHandlerSubscriptionProfileOption:
    def test_subscription_profile_production(self, test_domain):
        class OrderCommandHandler(
            CommandHandler,
            part_of=Order,
            subscription_profile=SubscriptionProfile.PRODUCTION,
        ):
            pass

        test_domain.register(OrderCommandHandler)

        assert (
            OrderCommandHandler.meta_.subscription_profile
            == SubscriptionProfile.PRODUCTION
        )

    def test_subscription_profile_fast(self, test_domain):
        class FastCommandHandler(
            CommandHandler,
            part_of=Order,
            subscription_profile=SubscriptionProfile.FAST,
        ):
            pass

        test_domain.register(FastCommandHandler)

        assert FastCommandHandler.meta_.subscription_profile == SubscriptionProfile.FAST

    def test_subscription_profile_batch(self, test_domain):
        class BatchCommandHandler(
            CommandHandler,
            part_of=Order,
            subscription_profile=SubscriptionProfile.BATCH,
        ):
            pass

        test_domain.register(BatchCommandHandler)

        assert (
            BatchCommandHandler.meta_.subscription_profile == SubscriptionProfile.BATCH
        )

    def test_subscription_profile_debug(self, test_domain):
        class DebugCommandHandler(
            CommandHandler,
            part_of=Order,
            subscription_profile=SubscriptionProfile.DEBUG,
        ):
            pass

        test_domain.register(DebugCommandHandler)

        assert (
            DebugCommandHandler.meta_.subscription_profile == SubscriptionProfile.DEBUG
        )

    def test_subscription_profile_via_register(self, test_domain):
        class OrderCommandHandler(
            CommandHandler,
            part_of=Order,
            subscription_profile=SubscriptionProfile.FAST,
        ):
            pass

        test_domain.register(OrderCommandHandler)
        assert (
            OrderCommandHandler.meta_.subscription_profile == SubscriptionProfile.FAST
        )


class TestCommandHandlerSubscriptionConfigOption:
    def test_subscription_config_via_decorator(self, test_domain):
        class OrderCommandHandler(
            CommandHandler,
            part_of=Order,
            subscription_config={"messages_per_tick": 50, "max_retries": 5},
        ):
            pass

        test_domain.register(OrderCommandHandler)

        assert OrderCommandHandler.meta_.subscription_config == {
            "messages_per_tick": 50,
            "max_retries": 5,
        }

    def test_subscription_config_via_register(self, test_domain):
        class OrderCommandHandler(
            CommandHandler,
            part_of=Order,
            subscription_config={"retry_delay_seconds": 2},
        ):
            pass

        test_domain.register(OrderCommandHandler)
        assert OrderCommandHandler.meta_.subscription_config == {
            "retry_delay_seconds": 2
        }

    def test_subscription_config_with_various_options(self, test_domain):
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
        class OrderCommandHandler(
            CommandHandler,
            part_of=Order,
            subscription_type=SubscriptionType.STREAM,
            subscription_profile=SubscriptionProfile.PRODUCTION,
            subscription_config={"messages_per_tick": 100},
        ):
            pass

        test_domain.register(OrderCommandHandler)

        assert OrderCommandHandler.meta_.subscription_type == SubscriptionType.STREAM
        assert (
            OrderCommandHandler.meta_.subscription_profile
            == SubscriptionProfile.PRODUCTION
        )
        assert OrderCommandHandler.meta_.subscription_config == {
            "messages_per_tick": 100
        }

    def test_subscription_options_with_derived_stream_category(self, test_domain):
        test_domain.register(Order)

        class OrderCommandHandler(
            CommandHandler,
            part_of=Order,
            subscription_profile=SubscriptionProfile.PRODUCTION,
        ):
            pass

        test_domain.register(OrderCommandHandler)

        assert (
            OrderCommandHandler.meta_.stream_category
            == f"{Order.meta_.stream_category}:command"
        )
        assert (
            OrderCommandHandler.meta_.subscription_profile
            == SubscriptionProfile.PRODUCTION
        )


class TestCommandHandlerSubscriptionInheritance:
    def test_subscription_options_not_inherited_by_subclass(self, test_domain):
        """Subscription options are not automatically inherited by subclasses."""

        class BaseOrderCommandHandler(
            CommandHandler,
            part_of=Order,
            subscription_profile=SubscriptionProfile.PRODUCTION,
        ):
            pass

        test_domain.register(BaseOrderCommandHandler)

        class DerivedOrderCommandHandler(CommandHandler, part_of=Order):
            pass

        test_domain.register(DerivedOrderCommandHandler)

        assert (
            BaseOrderCommandHandler.meta_.subscription_profile
            == SubscriptionProfile.PRODUCTION
        )
        assert DerivedOrderCommandHandler.meta_.subscription_profile is None


class TestCommandHandlerMissingSubscriptionOptions:
    def test_command_handler_without_subscription_options(self, test_domain):
        class SimpleCommandHandler(CommandHandler, part_of=Order):
            pass

        test_domain.register(SimpleCommandHandler)

        assert SimpleCommandHandler.meta_.subscription_type is None
        assert SimpleCommandHandler.meta_.subscription_profile is None
        assert SimpleCommandHandler.meta_.subscription_config == {}

    def test_command_handler_with_partial_options(self, test_domain):
        class PartialHandler(
            CommandHandler,
            part_of=Order,
            subscription_profile=SubscriptionProfile.FAST,
        ):
            pass

        test_domain.register(PartialHandler)

        assert PartialHandler.meta_.subscription_type is None
        assert PartialHandler.meta_.subscription_profile == SubscriptionProfile.FAST
        assert PartialHandler.meta_.subscription_config == {}
