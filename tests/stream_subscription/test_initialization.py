import pytest

from protean import handle
from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.fields import Identifier, String
from protean.server.engine import Engine
from protean.server.subscription.stream_subscription import StreamSubscription
from protean.utils import fqn


class User(BaseAggregate):
    """A user who registers and receives a welcome email."""

    user_id: Identifier(identifier=True)
    email: String()
    name: String()


class UserRegistered(BaseEvent):
    """A user completed registration."""

    user_id: Identifier(required=True)
    email: String()
    name: String()


class SendWelcomeEmail(BaseCommand):
    """Send a welcome email to a user."""

    user_id: Identifier(required=True)
    email: String()


class UserEventHandler(BaseEventHandler):
    """Receive user registration events and take no action."""

    @handle(UserRegistered)
    def handle_user_registered(self, event):
        pass


class EmailCommandHandler(BaseCommandHandler):
    """Receive welcome email commands and take no action."""

    @handle(SendWelcomeEmail)
    def handle_send_welcome_email(self, command):
        pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(UserRegistered, part_of=User)
    test_domain.register(SendWelcomeEmail, part_of=User)
    test_domain.register(UserEventHandler, part_of=User)
    test_domain.register(EmailCommandHandler, part_of=User)
    test_domain.init(traverse=False)


@pytest.fixture
def engine(test_domain):
    with test_domain.domain_context():
        return Engine(test_domain, test_mode=True)


@pytest.mark.redis
def test_subscription_creation_with_event_handler(test_domain, engine):
    with test_domain.domain_context():
        subscription = StreamSubscription(
            engine=engine, stream_category="user", handler=UserEventHandler
        )

        assert subscription.handler == UserEventHandler
        assert subscription.stream_category == "user"
        assert subscription.subscriber_name == fqn(UserEventHandler)
        assert subscription.subscriber_class_name == "UserEventHandler"
        assert subscription.consumer_group == fqn(UserEventHandler)
        assert subscription.dlq_stream == "user:dlq"

        assert "UserEventHandler" in subscription.subscription_id
        # The ID joins the name, hostname, pid and a random part. A hostname may
        # hold hyphens, so 4 is a minimum.
        assert len(subscription.subscription_id.split("-")) >= 4


@pytest.mark.redis
def test_subscription_creation_with_command_handler(test_domain, engine):
    with test_domain.domain_context():
        subscription = StreamSubscription(
            engine=engine, stream_category="email", handler=EmailCommandHandler
        )

        assert subscription.handler == EmailCommandHandler
        assert subscription.stream_category == "email"
        assert subscription.subscriber_name == fqn(EmailCommandHandler)
        assert subscription.subscriber_class_name == "EmailCommandHandler"
        assert subscription.consumer_group == fqn(EmailCommandHandler)
        assert subscription.dlq_stream == "email:dlq"


@pytest.mark.redis
async def test_successful_initialization(test_domain, engine):
    with test_domain.domain_context():
        subscription = StreamSubscription(
            engine=engine, stream_category="user", handler=UserEventHandler
        )

        assert subscription.broker is None

        await subscription.initialize()

        assert subscription.broker is not None
        assert subscription.broker == test_domain.brokers.get("default")


@pytest.mark.redis
async def test_initialization_fails_without_default_broker(test_domain, engine):
    with test_domain.domain_context():
        original_broker = test_domain.brokers.get("default")
        if "default" in test_domain.brokers._brokers:
            del test_domain.brokers._brokers["default"]

        try:
            subscription = StreamSubscription(
                engine=engine, stream_category="user", handler=UserEventHandler
            )

            with pytest.raises(RuntimeError, match="No default broker configured"):
                await subscription.initialize()
        finally:
            if original_broker:
                test_domain.brokers._brokers["default"] = original_broker


@pytest.mark.redis
def test_default_configuration_values(test_domain, engine):
    with test_domain.domain_context():
        server_config = test_domain.config.get("server", {})
        stream_config = server_config.get("stream_subscription", {})

        subscription = StreamSubscription(
            engine=engine, stream_category="user", handler=UserEventHandler
        )

        assert subscription.messages_per_tick == server_config.get(
            "messages_per_tick", 10
        )
        assert subscription.blocking_timeout_ms == stream_config.get(
            "blocking_timeout_ms", 5000
        )
        assert subscription.max_retries == stream_config.get("max_retries", 3)
        assert subscription.retry_delay_seconds == stream_config.get(
            "retry_delay_seconds", 1
        )
        assert subscription.enable_dlq == stream_config.get("enable_dlq", True)


@pytest.mark.redis
def test_custom_configuration_values(test_domain, engine):
    with test_domain.domain_context():
        custom_config = {
            "messages_per_tick": 5,
            "blocking_timeout_ms": 2000,
            "max_retries": 5,
            "retry_delay_seconds": 2,
            "enable_dlq": False,
        }

        subscription = StreamSubscription(
            engine=engine,
            stream_category="user",
            handler=UserEventHandler,
            **custom_config,
        )

        assert subscription.messages_per_tick == 5
        assert subscription.blocking_timeout_ms == 2000
        assert subscription.max_retries == 5
        assert subscription.retry_delay_seconds == 2
        assert subscription.enable_dlq is False


@pytest.mark.redis
def test_config_values_from_domain_toml(test_domain, engine):
    with test_domain.domain_context():
        subscription = StreamSubscription(
            engine=engine, stream_category="user", handler=UserEventHandler
        )

        # The expected values come from the domain.toml beside this file.
        assert subscription.messages_per_tick == 5
        assert subscription.blocking_timeout_ms == 100
        assert subscription.max_retries == 2
        assert subscription.retry_delay_seconds == 0.001
        assert subscription.enable_dlq is True


@pytest.mark.redis
def test_consumer_naming_consistency(test_domain, engine):
    with test_domain.domain_context():
        subscription = StreamSubscription(
            engine=engine, stream_category="user", handler=UserEventHandler
        )

        assert subscription.consumer_name == subscription.subscription_id

        assert subscription.consumer_group == subscription.subscriber_name
        assert subscription.consumer_group == fqn(UserEventHandler)


@pytest.mark.redis
def test_dlq_stream_naming(test_domain, engine):
    with test_domain.domain_context():
        subscription = StreamSubscription(
            engine=engine, stream_category="user_events", handler=UserEventHandler
        )

        assert subscription.dlq_stream == "user_events:dlq"


@pytest.mark.redis
def test_tick_interval_set_to_zero_for_blocking_reads(test_domain, engine):
    with test_domain.domain_context():
        subscription = StreamSubscription(
            engine=engine, stream_category="user", handler=UserEventHandler
        )

        assert subscription.tick_interval == 0


@pytest.mark.redis
def test_subscription_id_includes_required_components(test_domain, engine):
    with test_domain.domain_context():
        subscription = StreamSubscription(
            engine=engine, stream_category="user", handler=UserEventHandler
        )

        parts = subscription.subscription_id.split("-")

        # The ID joins the class name, hostname, pid and a random part. A hostname
        # may hold hyphens, so 4 is a minimum.
        assert len(parts) >= 4
        assert parts[0] == "UserEventHandler"
        # The last two parts are the process ID and a random suffix.
        assert parts[-1]
        assert parts[-2]


@pytest.mark.redis
def test_multiple_subscriptions_have_unique_ids(test_domain, engine):
    with test_domain.domain_context():
        subscriptions = [
            StreamSubscription(
                engine=engine, stream_category=f"user_{i}", handler=UserEventHandler
            )
            for i in range(5)
        ]

        ids = [sub.subscription_id for sub in subscriptions]
        assert len(set(ids)) == len(ids)


@pytest.mark.redis
def test_subscription_names_derived_from_handler(test_domain, engine):
    with test_domain.domain_context():
        event_subscription = StreamSubscription(
            engine=engine, stream_category="user", handler=UserEventHandler
        )

        command_subscription = StreamSubscription(
            engine=engine, stream_category="email", handler=EmailCommandHandler
        )

        assert event_subscription.subscriber_name == fqn(UserEventHandler)
        assert command_subscription.subscriber_name == fqn(EmailCommandHandler)

        assert event_subscription.subscriber_class_name == "UserEventHandler"
        assert command_subscription.subscriber_class_name == "EmailCommandHandler"


@pytest.mark.redis
async def test_cleanup_keeps_retry_counts(test_domain, engine):
    # Shutdown calls ``cleanup`` while the current batch can still be running. A
    # message that fails during that time keeps the count of its earlier attempts.
    with test_domain.domain_context():
        subscription = StreamSubscription(
            engine=engine, stream_category="user", handler=UserEventHandler
        )

        subscription.retry_counts["user:msg-1"] = 2
        subscription.retry_counts["user:msg-2"] = 1

        assert len(subscription.retry_counts) == 2

        await subscription.cleanup()

        assert subscription.retry_counts == {"user:msg-1": 2, "user:msg-2": 1}
