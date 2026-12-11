import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.core.process_manager import BaseProcessManager
from protean.fields import Identifier, String
from protean.server import Engine
from protean.server.subscription.event_store_subscription import EventStoreSubscription
from protean.server.subscription.factory import SubscriptionFactory
from protean.server.subscription.profiles import SubscriptionProfile, SubscriptionType
from protean.server.subscription.stream_subscription import StreamSubscription
from protean.utils.mixins import handle


class User(BaseAggregate):
    email: String()
    name: String()


class UserRegistered(BaseEvent):
    id: Identifier()
    email: String()


class RegisterUser(BaseCommand):
    email: String()
    name: String()


def dummy(*args):
    pass


class UserEventHandler(BaseEventHandler):
    """Reacts when a user registers."""

    @handle(UserRegistered)
    def handle_user_registered(self, event: UserRegistered) -> None:
        dummy(event)


class UserCommandHandler(BaseCommandHandler):
    """Takes requests to register a user."""

    @handle(RegisterUser)
    def handle_register_user(self, command: RegisterUser) -> None:
        dummy(command)


class ProductionEventHandler(BaseEventHandler):
    """Handler with PRODUCTION profile."""

    @handle(UserRegistered)
    def handle_event(self, event: UserRegistered) -> None:
        dummy(event)


class ProjectionHandler(BaseEventHandler):
    """Reacts to user registrations on an event-store subscription."""

    @handle(UserRegistered)
    def handle_event(self, event: UserRegistered) -> None:
        dummy(event)


class CustomConfigHandler(BaseEventHandler):
    """Reacts to user registrations with its own subscription settings."""

    @handle(UserRegistered)
    def handle_event(self, event: UserRegistered) -> None:
        dummy(event)


def _register_user_event_handler(test_domain):
    test_domain.register(User, event_sourced=True)
    test_domain.register(UserRegistered, part_of=User)
    test_domain.register(UserEventHandler, part_of=User)
    test_domain.init(traverse=False)


def _subscription_for(engine, handler_cls):
    return engine._subscriptions[f"{handler_cls.__module__}.{handler_cls.__qualname__}"]


class TestEngineSubscriptionFactoryIntegration:
    def test_engine_exposes_a_subscription_factory_bound_to_it(self, test_domain):
        _register_user_event_handler(test_domain)

        engine = Engine(test_domain, test_mode=True)

        assert isinstance(engine._subscription_factory, SubscriptionFactory)
        assert engine.subscription_factory is engine._subscription_factory
        assert engine.subscription_factory.engine is engine


class TestEngineSubscriptionCreation:
    def test_event_handler_subscription_reads_the_part_of_stream(self, test_domain):
        test_domain.config["server"]["default_subscription_type"] = "stream"
        _register_user_event_handler(test_domain)

        engine = Engine(test_domain, test_mode=True)

        subscription = _subscription_for(engine, UserEventHandler)
        assert subscription.engine is engine
        assert subscription.handler == UserEventHandler
        assert subscription.stream_category == User.meta_.stream_category

    def test_creates_subscription_for_command_handler(self, test_domain):
        test_domain.register(User, event_sourced=True)
        test_domain.register(RegisterUser, part_of=User)
        test_domain.register(UserCommandHandler, part_of=User)
        test_domain.init(traverse=False)

        engine = Engine(test_domain, test_mode=True)

        # CommandDispatcher groups by stream category
        stream_category = User.meta_.stream_category + ":command"
        subscription_key = f"commands:{stream_category}"
        assert subscription_key in engine._subscriptions
        assert (
            engine._subscriptions[subscription_key].stream_category == stream_category
        )

    def test_creates_multiple_subscriptions(self, test_domain):
        test_domain.register(User, event_sourced=True)
        test_domain.register(UserRegistered, part_of=User)
        test_domain.register(RegisterUser, part_of=User)
        test_domain.register(UserEventHandler, part_of=User)
        test_domain.register(UserCommandHandler, part_of=User)
        test_domain.init(traverse=False)

        engine = Engine(test_domain, test_mode=True)

        assert len(engine._subscriptions) == 2


class TestEngineSubscriptionTypeSelection:
    @pytest.mark.parametrize(
        "default_type, expected_cls",
        [("stream", StreamSubscription), ("event_store", EventStoreSubscription)],
    )
    def test_uses_server_default_subscription_type(
        self, test_domain, default_type, expected_cls
    ):
        test_domain.config["server"]["default_subscription_type"] = default_type
        _register_user_event_handler(test_domain)

        engine = Engine(test_domain, test_mode=True)

        assert isinstance(_subscription_for(engine, UserEventHandler), expected_cls)

    def test_handler_subscription_type_and_stream_override_server_default(
        self, test_domain
    ):
        test_domain.config["server"]["default_subscription_type"] = "stream"

        test_domain.register(User, event_sourced=True)
        test_domain.register(UserRegistered, part_of=User)
        test_domain.register(
            ProjectionHandler,
            stream_category="$all",
            subscription_type=SubscriptionType.EVENT_STORE,
        )
        test_domain.init(traverse=False)

        engine = Engine(test_domain, test_mode=True)

        subscription = _subscription_for(engine, ProjectionHandler)
        assert isinstance(subscription, EventStoreSubscription)
        assert subscription.stream_category == "$all"


class TestEngineSubscriptionProfile:
    def test_uses_handler_subscription_profile(self, test_domain):
        test_domain.config["server"]["default_subscription_type"] = "stream"

        test_domain.register(User, event_sourced=True)
        test_domain.register(UserRegistered, part_of=User)
        test_domain.register(
            ProductionEventHandler,
            part_of=User,
            subscription_profile=SubscriptionProfile.PRODUCTION,
        )
        test_domain.init(traverse=False)

        engine = Engine(test_domain, test_mode=True)

        subscription = _subscription_for(engine, ProductionEventHandler)

        # The PRODUCTION profile sets these values.
        assert subscription.messages_per_tick == 100
        assert subscription.max_retries == 3

    def test_uses_server_default_subscription_profile(self, test_domain):
        # A fresh server table holds only the two settings under test.
        test_domain.config["server"] = {
            "default_subscription_type": "stream",
            "default_subscription_profile": "batch",
        }
        _register_user_event_handler(test_domain)

        engine = Engine(test_domain, test_mode=True)

        # The BATCH profile sets this value.
        assert _subscription_for(engine, UserEventHandler).messages_per_tick == 500


class TestEngineInferStreamCategory:
    def test_infer_stream_category_from_explicit(self, test_domain):
        test_domain.register(User, event_sourced=True)
        test_domain.register(UserRegistered, part_of=User)
        test_domain.register(
            ProjectionHandler,
            stream_category="custom-stream",
            subscription_type=SubscriptionType.EVENT_STORE,
        )
        test_domain.init(traverse=False)

        engine = Engine(test_domain, test_mode=True)
        stream_category = engine._infer_stream_category(ProjectionHandler)

        assert stream_category == "test::custom-stream"

    def test_infer_stream_category_raises_when_cannot_infer(self, test_domain):
        class OrphanHandler(BaseEventHandler):
            @handle(UserRegistered)
            def handle_event(self, event: UserRegistered) -> None:
                pass

        _register_user_event_handler(test_domain)

        engine = Engine(test_domain, test_mode=True)

        # OrphanHandler has meta_ but no stream_category or part_of
        with pytest.raises(ValueError, match="Cannot infer stream category"):
            engine._infer_stream_category(OrphanHandler)

    def test_infer_stream_category_raises_when_no_meta(self, test_domain):
        _register_user_event_handler(test_domain)

        engine = Engine(test_domain, test_mode=True)

        class NoMetaHandler:
            pass

        with pytest.raises(ValueError, match="has no meta_ attribute"):
            engine._infer_stream_category(NoMetaHandler)

    def test_infer_stream_category_from_part_of_aggregate_meta(self, test_domain):
        class LocalUserEventHandler(BaseEventHandler):
            @handle(UserRegistered)
            def handle_event(self, event: UserRegistered) -> None:
                pass

        _register_user_event_handler(test_domain)
        test_domain.register(LocalUserEventHandler, part_of=User)
        engine = Engine(test_domain, test_mode=True)

        # Registration copies the aggregate's stream category onto the
        # handler; clear it so only part_of is left to infer from.
        LocalUserEventHandler.meta_.stream_category = None

        result = engine._infer_stream_category(LocalUserEventHandler)
        assert result == User.meta_.stream_category


class TestEngineConfigPriority:
    def test_handler_config_overrides_server_config(self, test_domain):
        test_domain.config["server"]["default_subscription_type"] = "stream"
        test_domain.config["server"]["messages_per_tick"] = 200

        test_domain.register(User, event_sourced=True)
        test_domain.register(UserRegistered, part_of=User)
        test_domain.register(
            CustomConfigHandler,
            part_of=User,
            subscription_config={"messages_per_tick": 75, "max_retries": 10},
        )
        test_domain.init(traverse=False)

        engine = Engine(test_domain, test_mode=True)

        subscription = _subscription_for(engine, CustomConfigHandler)

        assert subscription.messages_per_tick == 75
        assert subscription.max_retries == 10

    def test_handler_profile_overrides_server_profile(self, test_domain):
        test_domain.config["server"]["default_subscription_type"] = "stream"
        test_domain.config["server"]["default_subscription_profile"] = "batch"

        test_domain.register(User, event_sourced=True)
        test_domain.register(UserRegistered, part_of=User)
        test_domain.register(
            ProductionEventHandler,
            part_of=User,
            subscription_profile=SubscriptionProfile.FAST,
        )
        test_domain.init(traverse=False)

        engine = Engine(test_domain, test_mode=True)

        # The FAST profile sets 10 messages per tick. The BATCH profile sets 500.
        assert _subscription_for(engine, ProductionEventHandler).messages_per_tick == 10


class Order(BaseAggregate):
    customer_id: Identifier()


class OrderPlaced(BaseEvent):
    order_id: Identifier()


class Payment(BaseAggregate):
    order_id: Identifier()


class PaymentConfirmed(BaseEvent):
    order_id: Identifier()


class OrderFulfillmentPM(BaseProcessManager):
    order_id: Identifier()
    status: String(default="new")

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_order_placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id

    @handle(PaymentConfirmed, correlate="order_id")
    def on_payment_confirmed(self, event: PaymentConfirmed) -> None:
        self.status = "paid"


class TestEngineProcessManagerSubscriptions:
    def test_creates_one_subscription_per_pm_stream_category(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderPlaced, part_of=Order)
        test_domain.register(Payment)
        test_domain.register(PaymentConfirmed, part_of=Payment)
        test_domain.register(
            OrderFulfillmentPM,
            stream_categories=["test::order", "test::payment"],
        )
        test_domain.init(traverse=False)

        engine = Engine(test_domain, test_mode=True)

        pm_name = f"{OrderFulfillmentPM.__module__}.{OrderFulfillmentPM.__qualname__}"
        for stream_category in ("test::order", "test::payment"):
            subscription = engine._subscriptions[f"{pm_name}-{stream_category}"]
            assert subscription.handler == OrderFulfillmentPM
            assert subscription.stream_category == stream_category
