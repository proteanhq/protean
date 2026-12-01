"""Handle several Account events in one handler class, one `@handle` method each.

Usage:
    account = Account(account_id="ACC-001", email="alice@example.com", name="Alice")
    domain.repository_for(Account).add(account)
    domain.process(RegisterAccount(account_id="ACC-001"))
    # AccountNotifier handles AccountRegistered event

    domain.process(SuspendAccount(account_id="ACC-001", reason="Suspicious activity"))
    # AccountNotifier handles AccountSuspended event
"""

from protean import Domain, current_domain, handle
from protean.exceptions import ObjectNotFoundError
from protean.fields import Identifier, String, Text

domain = Domain()
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"


@domain.command(part_of="Account")
class RegisterAccount:
    """A request to register an account."""

    account_id: Identifier(required=True)


@domain.command(part_of="Account")
class SuspendAccount:
    """A request to suspend an account."""

    account_id: Identifier(required=True)
    reason: String(required=True)


@domain.command(part_of="Account")
class ReactivateAccount:
    """A request to reactivate a suspended account."""

    account_id: Identifier(required=True)


@domain.command(part_of="Notification")
class SendNotification:
    """A request to create one notification."""

    notification_id: Identifier(required=True)
    account_id: Identifier(required=True)
    notification_type: String(required=True)
    message: Text(required=True)


@domain.event(part_of="Account")
class AccountRegistered:
    """Raised when a new account is registered."""

    account_id: Identifier(required=True)
    email: String(required=True)
    name: String(required=True)


@domain.event(part_of="Account")
class AccountSuspended:
    """Raised when an account is suspended."""

    account_id: Identifier(required=True)
    reason: String(required=True)


@domain.event(part_of="Account")
class AccountReactivated:
    """Raised when a suspended account is reactivated."""

    account_id: Identifier(required=True)


@domain.aggregate
class Account:
    """A user account that is registered, suspended and reactivated."""

    account_id: Identifier(identifier=True)
    email: String(required=True)
    name: String(required=True)
    status: String(default="pending")
    suspended_reason: String()

    def register(self):
        self.status = "active"
        self.raise_(
            AccountRegistered(
                account_id=self.account_id,
                email=self.email,
                name=self.name,
            )
        )

    def suspend(self, reason: str):
        if self.status != "active":
            raise ValueError(f"Cannot suspend account in '{self.status}' status")
        self.status = "suspended"
        self.suspended_reason = reason
        self.raise_(
            AccountSuspended(
                account_id=self.account_id,
                reason=reason,
            )
        )

    def reactivate(self):
        if self.status != "suspended":
            raise ValueError(f"Cannot reactivate account in '{self.status}' status")
        self.status = "active"
        self.suspended_reason = None
        self.raise_(AccountReactivated(account_id=self.account_id))


@domain.aggregate
class Notification:
    """A message sent to an account holder, one per event that caused it."""

    notification_id: Identifier(identifier=True)
    account_id: Identifier(required=True)
    notification_type: String(required=True)
    message: Text(required=True)


@domain.command_handler(part_of=Account)
class AccountCommandHandler:
    """Handles the commands that change an Account."""

    @handle(RegisterAccount)
    def register_account(self, command: RegisterAccount):
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.register()
        repo.add(account)

    @handle(SuspendAccount)
    def suspend_account(self, command: SuspendAccount):
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.suspend(reason=command.reason)
        repo.add(account)

    @handle(ReactivateAccount)
    def reactivate_account(self, command: ReactivateAccount):
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.reactivate()
        repo.add(account)


@domain.command_handler(part_of=Notification)
class NotificationCommandHandler:
    """Handles the commands that change a Notification."""

    @handle(SendNotification)
    def send_notification(self, command: SendNotification):
        repo = current_domain.repository_for(Notification)
        try:
            repo.get(command.notification_id)
        except ObjectNotFoundError:
            repo.add(
                Notification(
                    notification_id=command.notification_id,
                    account_id=command.account_id,
                    notification_type=command.notification_type,
                    message=command.message,
                )
            )
        else:
            return  # Already sent. A second one would notify the user twice.


@domain.event_handler(part_of=Account)
class AccountNotifier:
    """Sends a notification for each account lifecycle event."""

    @handle(AccountRegistered)
    def on_account_registered(self, event: AccountRegistered):
        current_domain.process(
            SendNotification(
                notification_id=event._metadata.headers.id,
                account_id=event.account_id,
                notification_type="welcome",
                message=f"Welcome {event.name}! Your account ({event.email}) "
                "is now active.",
            )
        )

    @handle(AccountSuspended)
    def on_account_suspended(self, event: AccountSuspended):
        current_domain.process(
            SendNotification(
                notification_id=event._metadata.headers.id,
                account_id=event.account_id,
                notification_type="suspension",
                message=f"Your account has been suspended. Reason: {event.reason}",
            )
        )

    @handle(AccountReactivated)
    def on_account_reactivated(self, event: AccountReactivated):
        current_domain.process(
            SendNotification(
                notification_id=event._metadata.headers.id,
                account_id=event.account_id,
                notification_type="reactivation",
                message="Your account has been reactivated. Welcome back!",
            )
        )


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        account = Account(
            account_id="ACC-001",
            email="alice@example.com",
            name="Alice Smith",
        )
        domain.repository_for(Account).add(account)
        domain.process(RegisterAccount(account_id="ACC-001"))
        print("Account registered - welcome notification sent")

        domain.process(
            SuspendAccount(account_id="ACC-001", reason="Suspicious activity detected")
        )
        print("Account suspended - suspension notification sent")

        domain.process(ReactivateAccount(account_id="ACC-001"))
        print("Account reactivated - reactivation notification sent")

        notifications = domain.repository_for(Notification).query.all().items
        assert sorted(n.notification_type for n in notifications) == [
            "reactivation",
            "suspension",
            "welcome",
        ]
