from types import SimpleNamespace

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.fields import Identifier, String
from protean.port.broker import BrokerCapabilities
from protean.server import Engine
from protean.server.subscription.event_store_subscription import EventStoreSubscription
from protean.server.subscription.factory import (
    SubscriptionFactory,
    broker_supports_partitioning,
)
from protean.server.subscription.profiles import SubscriptionProfile, SubscriptionType
from protean.server.subscription.stream_subscription import StreamSubscription
from protean.utils.mixins import handle


class User(BaseAggregate):
    email: String()
    name: String()


class UserRegistered(BaseEvent):
    id: Identifier()
    email: String()
    name: String()


class RegisterUser(BaseCommand):
    email: String()
    name: String()


def dummy(*args):
    pass


# The engine fixture calls register() with each handler's subscription options.
class UserEventHandler(BaseEventHandler):
    @handle(UserRegistered)
    def handle_user_registered(self, event: UserRegistered) -> None:
        dummy(event)


class UserCommandHandler(BaseCommandHandler):
    @handle(RegisterUser)
    def handle_register_user(self, command: RegisterUser) -> None:
        dummy(command)


class ProductionHandler(BaseEventHandler):
    """Registered with the PRODUCTION profile."""

    @handle(UserRegistered)
    def handle_event(self, event: UserRegistered) -> None:
        dummy(event)


class ProjectionHandler(BaseEventHandler):
    """Registered with the EVENT_STORE subscription type, as a projection uses."""

    @handle(UserRegistered)
    def handle_event(self, event: UserRegistered) -> None:
        dummy(event)


class FastHandler(BaseEventHandler):
    """Registered with the FAST profile."""

    @handle(UserRegistered)
    def handle_event(self, event: UserRegistered) -> None:
        dummy(event)


class BatchHandler(BaseEventHandler):
    """Registered with the BATCH profile."""

    @handle(UserRegistered)
    def handle_event(self, event: UserRegistered) -> None:
        dummy(event)


class CustomConfigHandler(BaseEventHandler):
    """Registered with its own subscription_config."""

    @handle(UserRegistered)
    def handle_event(self, event: UserRegistered) -> None:
        dummy(event)


class ProfileWithOverridesHandler(BaseEventHandler):
    """Registered with the PRODUCTION profile and its own messages_per_tick."""

    @handle(UserRegistered)
    def handle_event(self, event: UserRegistered) -> None:
        dummy(event)


@pytest.fixture
def engine(test_domain):
    # The default-path tests assert that the factory builds a StreamSubscription.
    test_domain.config["server"]["default_subscription_type"] = "stream"

    test_domain.register(User, event_sourced=True)
    test_domain.register(UserRegistered, part_of=User)
    test_domain.register(RegisterUser, part_of=User)

    test_domain.register(UserEventHandler, part_of=User)
    test_domain.register(UserCommandHandler, part_of=User)
    test_domain.register(
        ProductionHandler,
        part_of=User,
        subscription_profile=SubscriptionProfile.PRODUCTION,
    )
    test_domain.register(
        ProjectionHandler,
        stream_category="$all",
        subscription_type=SubscriptionType.EVENT_STORE,
    )
    test_domain.register(
        FastHandler,
        part_of=User,
        subscription_profile=SubscriptionProfile.FAST,
    )
    test_domain.register(
        BatchHandler,
        part_of=User,
        subscription_profile=SubscriptionProfile.BATCH,
    )
    test_domain.register(
        CustomConfigHandler,
        part_of=User,
        subscription_config={
            "messages_per_tick": 75,
            "max_retries": 10,
            "enable_dlq": False,
        },
    )
    test_domain.register(
        ProfileWithOverridesHandler,
        part_of=User,
        subscription_profile=SubscriptionProfile.PRODUCTION,
        subscription_config={"messages_per_tick": 50},
    )
    test_domain.init(traverse=False)

    return Engine(test_domain, test_mode=True)


@pytest.fixture
def factory(engine):
    return SubscriptionFactory(engine)


class TestSubscriptionFactoryInitialization:
    def test_factory_holds_engine_and_config_resolver(self, engine):
        factory = SubscriptionFactory(engine)

        assert factory.engine is engine
        assert factory.config_resolver is not None
        assert factory.config_resolver._domain is engine.domain


class TestSubscriptionFactoryCreateStreamSubscription:
    @pytest.mark.parametrize(
        "handler, stream_category",
        [
            (UserEventHandler, "my-app::domain-events:v2"),
            (UserCommandHandler, "commands"),
        ],
    )
    def test_creates_stream_subscription_by_default(
        self, factory, handler, stream_category
    ):
        subscription = factory.create_subscription(
            handler=handler,
            stream_category=stream_category,
        )

        assert isinstance(subscription, StreamSubscription)
        assert subscription.stream_category == stream_category
        assert subscription.handler == handler
        assert subscription.engine is factory.engine
        assert handler.__name__ in subscription.subscriber_name

    @pytest.mark.parametrize(
        "handler, expected",
        [
            (
                ProductionHandler,
                {
                    "messages_per_tick": 100,
                    "blocking_timeout_ms": 5000,
                    "max_retries": 3,
                    "enable_dlq": True,
                },
            ),
            (
                FastHandler,
                {
                    "messages_per_tick": 10,
                    "blocking_timeout_ms": 100,
                    "max_retries": 2,
                    "retry_delay_seconds": 0,
                },
            ),
            (
                BatchHandler,
                {
                    "messages_per_tick": 500,
                    "blocking_timeout_ms": 10000,
                    "max_retries": 5,
                },
            ),
            (
                CustomConfigHandler,
                {"messages_per_tick": 75, "max_retries": 10, "enable_dlq": False},
            ),
            (
                ProfileWithOverridesHandler,
                # Override value, then a value kept from the PRODUCTION profile
                {"messages_per_tick": 50, "blocking_timeout_ms": 5000},
            ),
        ],
    )
    def test_creates_stream_subscription_with_handler_settings(
        self, factory, handler, expected
    ):
        subscription = factory.create_subscription(
            handler=handler,
            stream_category="orders",
        )

        assert isinstance(subscription, StreamSubscription)
        for attr, value in expected.items():
            assert getattr(subscription, attr) == value


class TestSubscriptionFactoryCreateEventStoreSubscription:
    def test_creates_event_store_subscription_when_configured(self, factory):
        subscription = factory.create_subscription(
            handler=ProjectionHandler,
            stream_category="$all",
        )

        assert isinstance(subscription, EventStoreSubscription)
        assert subscription.stream_category == "$all"
        assert subscription.handler == ProjectionHandler
        # EventStoreSubscription uses position tracking, not DLQ
        assert subscription.position_update_interval > 0


class TestSubscriptionFactoryWithServerConfig:
    def test_uses_server_default_subscription_type(self, test_domain):
        test_domain.config["server"] = {
            "default_subscription_type": "event_store",
        }

        test_domain.register(User, event_sourced=True)
        test_domain.register(UserRegistered, part_of=User)
        test_domain.register(UserEventHandler, part_of=User)
        test_domain.init(traverse=False)

        engine = Engine(test_domain, test_mode=True)
        factory = SubscriptionFactory(engine)

        subscription = factory.create_subscription(
            handler=UserEventHandler,
            stream_category="test",
        )

        assert isinstance(subscription, EventStoreSubscription)

    def test_uses_server_default_subscription_profile(self, test_domain):
        test_domain.config["server"] = {
            "default_subscription_profile": "batch",
        }

        test_domain.register(User, event_sourced=True)
        test_domain.register(UserRegistered, part_of=User)
        test_domain.register(UserEventHandler, part_of=User)
        test_domain.init(traverse=False)

        engine = Engine(test_domain, test_mode=True)
        factory = SubscriptionFactory(engine)

        subscription = factory.create_subscription(
            handler=UserEventHandler,
            stream_category="test",
        )

        assert isinstance(subscription, StreamSubscription)
        assert subscription.messages_per_tick == 500  # BATCH profile

    def test_uses_server_stream_subscription_settings(self, test_domain):
        test_domain.config["server"] = {
            "stream_subscription": {
                "blocking_timeout_ms": 2000,
                "max_retries": 7,
            }
        }

        test_domain.register(User, event_sourced=True)
        test_domain.register(UserRegistered, part_of=User)
        test_domain.register(UserEventHandler, part_of=User)
        test_domain.init(traverse=False)

        engine = Engine(test_domain, test_mode=True)
        factory = SubscriptionFactory(engine)

        subscription = factory.create_subscription(
            handler=UserEventHandler,
            stream_category="test",
        )

        assert isinstance(subscription, StreamSubscription)
        assert subscription.blocking_timeout_ms == 2000
        assert subscription.max_retries == 7

    def test_handler_meta_overrides_server_config(self, test_domain):
        test_domain.config["server"] = {
            "default_subscription_type": "stream",
            "messages_per_tick": 200,
        }

        test_domain.register(User, event_sourced=True)
        test_domain.register(UserRegistered, part_of=User)
        test_domain.register(
            ProjectionHandler,
            stream_category="$all",
            subscription_type=SubscriptionType.EVENT_STORE,
        )
        test_domain.init(traverse=False)

        engine = Engine(test_domain, test_mode=True)
        factory = SubscriptionFactory(engine)

        subscription = factory.create_subscription(
            handler=ProjectionHandler,
            stream_category="$all",
        )

        assert isinstance(subscription, EventStoreSubscription)


class TestSubscriptionFactoryLogging:
    def test_logs_resolved_configuration(self, factory, caplog):
        import logging

        with caplog.at_level(
            logging.DEBUG, logger="protean.server.subscription.factory"
        ):
            factory.create_subscription(
                handler=ProductionHandler,
                stream_category="orders",
            )

        configuration = [
            record
            for record in caplog.records
            if record.getMessage().startswith(
                "Subscription configuration for 'ProductionHandler': type=STREAM,"
            )
        ]
        assert [record.levelno for record in configuration] == [logging.DEBUG]
        assert "Created StreamSubscription" in caplog.text


class TestSubscriptionFactoryAttributes:
    def test_generates_unique_subscription_id(self, factory):
        sub1 = factory.create_subscription(
            handler=UserEventHandler,
            stream_category="test",
        )
        sub2 = factory.create_subscription(
            handler=UserEventHandler,
            stream_category="test",
        )

        assert sub1.subscription_id != sub2.subscription_id


class TestSubscriptionFactoryConfigResolution:
    def test_priority_chain_is_respected(self, test_domain):
        test_domain.config["server"]["default_subscription_type"] = "stream"
        test_domain.config["server"]["default_subscription_profile"] = (
            "batch"  # Would give 500 messages
        )
        test_domain.config["server"]["subscriptions"] = {
            "ProfileWithOverridesHandler": {
                "messages_per_tick": 300,  # Would override to 300
            }
        }

        test_domain.register(User, event_sourced=True)
        test_domain.register(UserRegistered, part_of=User)
        test_domain.register(
            ProfileWithOverridesHandler,
            part_of=User,
            subscription_profile=SubscriptionProfile.PRODUCTION,
            subscription_config={"messages_per_tick": 50},
        )
        test_domain.init(traverse=False)

        engine = Engine(test_domain, test_mode=True)
        factory = SubscriptionFactory(engine)

        subscription = factory.create_subscription(
            handler=ProfileWithOverridesHandler,
            stream_category="test",
        )

        # Handler Meta (50) should override server handler config (300)
        # which would override server default profile BATCH (500)
        assert subscription.messages_per_tick == 50


class TestBrokerSupportsPartitioning:
    def test_no_default_broker_does_not_partition(self):
        domain = SimpleNamespace(brokers={})

        assert broker_supports_partitioning(domain) is False

    def test_broker_without_stream_partitioning_does_not_partition(self):
        broker = SimpleNamespace(capabilities=BrokerCapabilities.PUBLISH)
        domain = SimpleNamespace(brokers={"default": broker})

        assert broker_supports_partitioning(domain) is False

    def test_broker_with_stream_partitioning_partitions(self):
        broker = SimpleNamespace(
            capabilities=BrokerCapabilities.PUBLISH
            | BrokerCapabilities.STREAM_PARTITIONING
        )
        domain = SimpleNamespace(brokers={"default": broker})

        assert broker_supports_partitioning(domain) is True
