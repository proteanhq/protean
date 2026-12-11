"""End-to-end tests for StreamSubscription against a real Redis broker."""

import asyncio
from uuid import uuid4

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.fields import Identifier, Integer, String
from protean.server.engine import Engine
from protean.server.subscription.stream_subscription import StreamSubscription
from protean.utils import fqn
from protean.utils.eventing import Message
from protean.utils.globals import current_domain
from protean.utils.mixins import handle

failed_count = 0


class User(BaseAggregate):
    email: String(identifier=True)
    name: String()
    password_hash: String()

    @classmethod
    def register(cls, email: str, name: str, password: str):
        user = cls(
            email=email,
            name=name,
            password_hash=f"hashed_{password}",
        )
        user.raise_(
            UserRegistered(
                email=user.email,
                name=user.name,
            )
        )
        return user


class UserRegistered(BaseEvent):
    email: String(required=True)
    name: String(required=True)


class SendWelcomeEmail(BaseCommand):
    email: String(required=True)
    name: String(required=True)


class Notification(BaseAggregate):
    notification_id: Identifier(identifier=True)
    user_email: String()
    message: String()
    sent_count: Integer(default=0)

    @classmethod
    def create(cls, user_email: str, message: str):
        return cls(
            notification_id=str(uuid4()),
            user_email=user_email,
            message=message,
        )

    def mark_sent(self):
        self.sent_count += 1


class WelcomeEmailHandler(BaseEventHandler):
    """Send a SendWelcomeEmail command when a user registers."""

    @handle(UserRegistered)
    def send_welcome(self, event: UserRegistered):
        current_domain.process(
            SendWelcomeEmail(
                email=event.email,
                name=event.name,
            )
        )


class NotificationCommandHandler(BaseCommandHandler):
    """Store a sent notification for each SendWelcomeEmail command."""

    @handle(SendWelcomeEmail)
    def handle_send_welcome(self, command: SendWelcomeEmail):
        notification = Notification.create(
            user_email=command.email,
            message=f"Welcome {command.name}!",
        )
        notification.mark_sent()
        current_domain.repository_for(Notification).add(notification)


class AlwaysFailingHandler(BaseEventHandler):
    @handle(UserRegistered)
    def process(self, event):
        raise Exception("Always fails")


class FailingHandler(BaseEventHandler):
    @handle(UserRegistered)
    def process(self, event):
        global failed_count
        if failed_count < 2:
            failed_count += 1
            raise Exception("Simulated failure")


@pytest.mark.redis
class TestEndToEndFlow:
    @pytest.fixture(autouse=True)
    def setup(self, test_domain):
        test_domain.config["server"]["default_subscription_type"] = "stream"

        test_domain.register(User)
        test_domain.register(Notification)

        test_domain.register(UserRegistered, part_of=User)
        test_domain.register(AlwaysFailingHandler, part_of=User)
        test_domain.register(FailingHandler, part_of=User)
        test_domain.register(SendWelcomeEmail, part_of=Notification)

        test_domain.register(WelcomeEmailHandler, part_of=User)
        test_domain.register(NotificationCommandHandler, part_of=Notification)

        test_domain.init(traverse=False)

    @pytest.mark.asyncio
    async def test_stream_subscription_in_engine(self, test_domain):
        assert test_domain.config["server"]["default_subscription_type"] == "stream"

        engine = Engine(test_domain, test_mode=True)

        for subscription in engine._subscriptions.values():
            assert isinstance(subscription, StreamSubscription)

        server_config = test_domain.config["server"]
        stream_config = server_config["stream_subscription"]
        for subscription in engine._subscriptions.values():
            assert subscription.messages_per_tick == server_config["messages_per_tick"]
            assert (
                subscription.blocking_timeout_ms == stream_config["blocking_timeout_ms"]
            )
            assert subscription.max_retries == stream_config["max_retries"]
            assert (
                subscription.retry_delay_seconds == stream_config["retry_delay_seconds"]
            )
            assert subscription.enable_dlq == stream_config["enable_dlq"]

    def test_event_to_command_subscriptions_registered(self, test_domain):
        engine = Engine(test_domain, test_mode=True)

        assert fqn(WelcomeEmailHandler) in engine._subscriptions

        # A CommandDispatcher groups the command handlers under a
        # "commands:{stream_category}" key.
        command_keys = [k for k in engine._subscriptions if k.startswith("commands:")]
        assert len(command_keys) > 0

    @pytest.mark.asyncio
    async def test_multiple_consumers_same_group(self, test_domain):
        # Two engines stand in for two server instances.
        engine1 = Engine(test_domain, test_mode=True)
        engine2 = Engine(test_domain, test_mode=True)

        handler_name = fqn(WelcomeEmailHandler)
        subscription1 = engine1._subscriptions[handler_name]
        subscription2 = engine2._subscriptions[handler_name]

        await subscription1.initialize()
        await subscription2.initialize()

        assert subscription1.consumer_group == subscription2.consumer_group
        assert subscription1.consumer_name != subscription2.consumer_name

        broker = test_domain.brokers["default"]
        messages = []
        for i in range(10):
            message = {
                "data": {
                    "email": f"user{i}@example.com",
                    "name": f"User {i}",
                },
                "metadata": {
                    "headers": {
                        "id": f"msg-{i}",
                        "type": "UserRegistered",
                        "stream": "email",
                        "time": "2024-01-01T00:00:00Z",
                    },
                    "envelope": {"specversion": "1.0"},
                },
            }
            msg_id = broker.publish("email", message)
            messages.append((msg_id, message))

        batch1 = await subscription1.get_next_batch_of_messages()
        batch2 = await subscription2.get_next_batch_of_messages()

        ids1 = {msg[0] for msg in batch1}
        ids2 = {msg[0] for msg in batch2}
        assert len(ids1.intersection(ids2)) == 0
        assert len(batch1) + len(batch2) <= 10

    @pytest.mark.asyncio
    async def test_retry_mechanism(self, test_domain):
        engine = Engine(test_domain, test_mode=True)

        handler = test_domain.registry.event_handlers[fqn(FailingHandler)].cls

        subscription = StreamSubscription(
            engine,
            "test",
            handler,
            max_retries=3,
            retry_delay_seconds=0.001,
            blocking_timeout_ms=100,
        )

        await subscription.initialize()

        broker = test_domain.brokers["default"]
        user = User.register(
            email="test@example.com",
            name="Test User",
            password="password123",
        )
        message = Message.from_domain_object(user._events[0])
        broker.publish("test", message.to_dict())

        for _attempt in range(3):
            messages = await subscription.get_next_batch_of_messages()
            if messages:
                await subscription.process_batch(messages)
                await asyncio.sleep(0.001)  # Wait out the retry delay.

        assert failed_count == 2  # Two failures, then the third attempt succeeds.

    @pytest.mark.asyncio
    async def test_dlq_for_permanently_failed_messages(self, test_domain):
        engine = Engine(test_domain, test_mode=True)

        handler = test_domain.registry.event_handlers[fqn(AlwaysFailingHandler)].cls

        subscription = StreamSubscription(
            engine,
            "failing",
            handler,
            max_retries=2,
            retry_delay_seconds=0.001,
            enable_dlq=True,
            blocking_timeout_ms=100,
        )

        await subscription.initialize()

        broker = test_domain.brokers["default"]
        message = {
            "data": {"email": "fail@example.com", "name": "Fail"},
            "metadata": {
                "headers": {
                    "id": "msg-dlq-test",
                    "type": "UserRegistered",
                    "stream": "failing",
                    "time": "2024-01-01T00:00:00Z",
                },
                "envelope": {"specversion": "1.0"},
            },
        }
        broker.publish("failing", message)

        for _ in range(3):
            messages = await subscription.get_next_batch_of_messages()
            if messages:
                await subscription.process_batch(messages)
                await asyncio.sleep(0.001)

        dlq_messages = broker.read("failing:dlq", "dlq-reader", 10)
        assert len(dlq_messages) > 0

        dlq_msg = dlq_messages[0][1]
        assert "_dlq_metadata" in dlq_msg
        assert dlq_msg["_dlq_metadata"]["original_stream"] == "failing"
        assert dlq_msg["_dlq_metadata"]["retry_count"] == 2
