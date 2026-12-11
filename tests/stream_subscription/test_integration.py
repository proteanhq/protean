"""Integration tests for StreamSubscription with a real Redis broker and engine."""

import asyncio
from uuid import uuid4

import pytest

from protean import handle
from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.fields import Boolean, Identifier, Integer, String
from protean.server.engine import Engine
from protean.server.subscription.stream_subscription import StreamSubscription
from protean.utils.eventing import Message


class Account(BaseAggregate):
    """A bank account that takes deposits and can be deactivated."""

    account_id: Identifier(identifier=True)
    email: String()
    balance: Integer(default=0)
    is_active: Boolean(default=True)

    @classmethod
    def create_account(cls, email):
        account = cls(account_id=str(uuid4()), email=email)
        account.raise_(
            AccountCreated(account_id=account.account_id, email=account.email)
        )
        return account

    def deposit(self, amount):
        if not self.is_active:
            raise ValueError("Account is not active")

        old_balance = self.balance
        self.balance += amount

        self.raise_(
            MoneyDeposited(
                account_id=self.account_id,
                amount=amount,
                new_balance=self.balance,
                old_balance=old_balance,
            )
        )

    def deactivate(self):
        if self.is_active:
            self.is_active = False
            self.raise_(AccountDeactivated(account_id=self.account_id))


class AccountCreated(BaseEvent):
    """A new account opened with its holder's email address."""

    account_id: Identifier(required=True)
    email: String()


class MoneyDeposited(BaseEvent):
    """A deposit raised the balance of an active account."""

    account_id: Identifier(required=True)
    amount: Integer()
    new_balance: Integer()
    old_balance: Integer()


class AccountDeactivated(BaseEvent):
    """An active account was closed to further deposits."""

    account_id: Identifier(required=True)


class SendWelcomeEmail(BaseCommand):
    """Send a welcome email to the holder of a new account."""

    account_id: Identifier(required=True)
    email: String()


class UpdateAccountStatus(BaseCommand):
    """Activate or deactivate an account."""

    account_id: Identifier(required=True)
    is_active: Boolean()


class AccountNotificationHandler(BaseEventHandler):
    """Notify the account holder of a new account or a deposit."""

    notifications_sent = []
    should_fail = False

    @handle(AccountCreated)
    def send_welcome_notification(self, event):
        if self.should_fail:
            raise Exception("Notification service unavailable")

        self.notifications_sent.append(
            {"type": "welcome", "account_id": event.account_id, "email": event.email}
        )

    @handle(MoneyDeposited)
    def send_deposit_notification(self, event):
        if self.should_fail:
            raise Exception("Notification service unavailable")

        self.notifications_sent.append(
            {
                "type": "deposit",
                "account_id": event.account_id,
                "amount": event.amount,
                "new_balance": event.new_balance,
            }
        )


class AccountAuditHandler(BaseEventHandler):
    """Record an audit entry for each account event."""

    audit_logs = []

    @handle(AccountCreated)
    def log_account_creation(self, event):
        self.audit_logs.append(
            {
                "action": "account_created",
                "account_id": event.account_id,
                "email": event.email,
            }
        )

    @handle(MoneyDeposited)
    def log_deposit(self, event):
        self.audit_logs.append(
            {
                "action": "money_deposited",
                "account_id": event.account_id,
                "amount": event.amount,
            }
        )

    @handle(AccountDeactivated)
    def log_deactivation(self, event):
        self.audit_logs.append(
            {"action": "account_deactivated", "account_id": event.account_id}
        )


class EmailCommandHandler(BaseCommandHandler):
    """Send the welcome email for a new account."""

    emails_sent = []
    should_fail = False

    @handle(SendWelcomeEmail)
    def send_welcome_email(self, command):
        if self.should_fail:
            raise Exception("Email service unavailable")

        self.emails_sent.append(
            {
                "type": "welcome",
                "account_id": command.account_id,
                "email": command.email,
            }
        )


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Account)
    test_domain.register(AccountCreated, part_of=Account)
    test_domain.register(MoneyDeposited, part_of=Account)
    test_domain.register(AccountDeactivated, part_of=Account)
    test_domain.register(SendWelcomeEmail, part_of=Account)
    test_domain.register(UpdateAccountStatus, part_of=Account)
    test_domain.register(AccountNotificationHandler, part_of=Account)
    test_domain.register(AccountAuditHandler, part_of=Account)
    test_domain.register(EmailCommandHandler, part_of=Account)
    test_domain.init(traverse=False)


@pytest.fixture
def engine(test_domain):
    with test_domain.domain_context():
        return Engine(test_domain, test_mode=True)


@pytest.fixture(autouse=True)
def reset_handler_state():
    AccountNotificationHandler.notifications_sent = []
    AccountNotificationHandler.should_fail = False
    AccountAuditHandler.audit_logs = []
    EmailCommandHandler.emails_sent = []
    EmailCommandHandler.should_fail = False
    yield
    AccountNotificationHandler.notifications_sent = []
    AccountNotificationHandler.should_fail = False
    AccountAuditHandler.audit_logs = []
    EmailCommandHandler.emails_sent = []
    EmailCommandHandler.should_fail = False


@pytest.mark.redis
async def test_complete_event_processing_workflow(test_domain, engine):
    with test_domain.domain_context():
        # A unique stream name keeps messages from other tests out of this stream.
        stream_name = f"account_notifications_{uuid4().hex[:8]}"

        subscription = StreamSubscription(
            engine=engine,
            stream_category=stream_name,
            handler=AccountNotificationHandler,
            blocking_timeout_ms=100,
        )

        account = Account.create_account("test@example.com")

        # ``repository.add`` clears ``_events``, so copy them first.
        events_to_publish = list(account._events)
        assert len(events_to_publish) > 0, "No events generated"

        test_domain.repository_for(Account).add(account)

        # The test publishes the events itself, in place of the outbox processor.
        for event in events_to_publish:
            message = Message.from_domain_object(event)
            msg_id = test_domain.brokers.get("default").publish(
                stream_name, message.to_dict()
            )
            assert msg_id, "Failed to publish message"

        await subscription.initialize()

        messages = await subscription.get_next_batch_of_messages()
        assert messages, "No messages retrieved from broker"

        result = await subscription.process_batch(messages)
        assert result > 0, f"No messages processed successfully. Result: {result}"

        assert len(AccountNotificationHandler.notifications_sent) == 1
        notification = AccountNotificationHandler.notifications_sent[0]
        assert notification["type"] == "welcome"
        assert notification["account_id"] == account.account_id
        assert notification["email"] == "test@example.com"


@pytest.mark.redis
async def test_multiple_handlers_same_event(test_domain, engine):
    with test_domain.domain_context():
        # Unique stream names keep messages from other tests out of these streams.
        notif_stream = f"account_notifications_{uuid4().hex[:8]}"
        audit_stream = f"account_audit_{uuid4().hex[:8]}"

        notification_subscription = StreamSubscription(
            engine=engine,
            stream_category=notif_stream,
            handler=AccountNotificationHandler,
            blocking_timeout_ms=100,
        )

        audit_subscription = StreamSubscription(
            engine=engine,
            stream_category=audit_stream,
            handler=AccountAuditHandler,
            blocking_timeout_ms=100,
        )

        await notification_subscription.initialize()
        await audit_subscription.initialize()

        account = Account.create_account("multi@example.com")
        account.deposit(100)

        # ``repository.add`` clears ``_events``, so copy them first.
        events_to_publish = list(account._events)

        test_domain.repository_for(Account).add(account)

        broker = test_domain.brokers.get("default")
        for event in events_to_publish:
            message = Message.from_domain_object(event)
            broker.publish(notif_stream, message.to_dict())
            broker.publish(audit_stream, message.to_dict())

        notification_messages = (
            await notification_subscription.get_next_batch_of_messages()
        )
        audit_messages = await audit_subscription.get_next_batch_of_messages()

        if notification_messages:
            await notification_subscription.process_batch(notification_messages)

        if audit_messages:
            await audit_subscription.process_batch(audit_messages)

        assert (
            len(AccountNotificationHandler.notifications_sent) == 2
        )  # A welcome and a deposit notification.
        # A creation and a deposit entry.
        assert len(AccountAuditHandler.audit_logs) == 2

        notification_types = [
            n["type"] for n in AccountNotificationHandler.notifications_sent
        ]
        assert "welcome" in notification_types
        assert "deposit" in notification_types

        audit_actions = [a["action"] for a in AccountAuditHandler.audit_logs]
        assert "account_created" in audit_actions
        assert "money_deposited" in audit_actions


@pytest.mark.redis
async def test_handler_failure_with_retry_and_dlq(test_domain, engine):
    with test_domain.domain_context():
        # A unique stream name keeps messages from other tests out of this stream.
        stream_name = f"account_notifications_{uuid4().hex[:8]}"

        AccountNotificationHandler.should_fail = True

        subscription = StreamSubscription(
            engine=engine,
            stream_category=stream_name,
            handler=AccountNotificationHandler,
            # One retry lets the message reach the DLQ within the single
            # ``process_batch`` call below.
            max_retries=1,
            retry_delay_seconds=0.001,
            enable_dlq=True,
            blocking_timeout_ms=100,
        )

        await subscription.initialize()

        dlq_messages = []
        original_publish = subscription.broker.publish

        def track_dlq(stream, message):
            if stream.endswith(":dlq"):
                dlq_messages.append((stream, message))
            return original_publish(stream, message)

        subscription.broker.publish = track_dlq

        account = Account.create_account("fail@example.com")

        # ``repository.add`` clears ``_events``, so copy them first.
        events_to_publish = list(account._events)
        test_domain.repository_for(Account).add(account)

        broker = test_domain.brokers.get("default")
        for event in events_to_publish:
            message = Message.from_domain_object(event)
            broker.publish(stream_name, message.to_dict())

        messages = await subscription.get_next_batch_of_messages()
        assert messages, "Should have messages to process"

        result = await subscription.process_batch(messages)
        assert result == 0

        # The message should have been moved to DLQ after exhausting retries
        # (max_retries=2, so after 2 attempts it goes to DLQ)
        # The process_batch already handles the retry logic internally

        assert len(dlq_messages) >= 1, "Should have at least one message in DLQ"
        assert dlq_messages[0][0] == f"{stream_name}:dlq"
        assert "_dlq_metadata" in dlq_messages[0][1]


@pytest.mark.redis
async def test_concurrent_subscription_processing(test_domain, engine):
    with test_domain.domain_context():
        stream_names = [f"stream_{i}_{uuid4().hex[:8]}" for i in range(3)]
        subscriptions = []
        for stream_name in stream_names:
            subscription = StreamSubscription(
                engine=engine,
                stream_category=stream_name,
                handler=AccountNotificationHandler,
                blocking_timeout_ms=100,
            )
            await subscription.initialize()
            subscriptions.append(subscription)

        broker = test_domain.brokers.get("default")
        for i, stream_name in enumerate(stream_names):
            account = Account.create_account(f"test{i}@example.com")
            # ``repository.add`` clears ``_events``, so copy them first.
            events_to_publish = list(account._events)
            test_domain.repository_for(Account).add(account)

            for event in events_to_publish:
                message = Message.from_domain_object(event)
                broker.publish(stream_name, message.to_dict())

        tasks = []
        for subscription in subscriptions:
            messages = await subscription.get_next_batch_of_messages()
            if messages:
                task = asyncio.create_task(subscription.process_batch(messages))
                tasks.append(task)

        results = await asyncio.gather(*tasks)

        assert all(result > 0 for result in results)
