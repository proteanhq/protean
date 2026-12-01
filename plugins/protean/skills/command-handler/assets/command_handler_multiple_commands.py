"""Handle several Account commands in one command handler, one @handle method each.

Usage:
    register_cmd = RegisterAccount(
        account_id="ACC-001",
        email="alice@example.com",
        name="Alice Smith",
    )
    domain.process(register_cmd, asynchronous=False)

    activate_cmd = ActivateAccount(account_id="ACC-001")
    domain.process(activate_cmd, asynchronous=False)
"""

from protean import Domain, handle
from protean.fields import Identifier, String

domain = Domain()


@domain.aggregate
class Account:
    """A user account that moves from pending to active to suspended."""

    account_id: Identifier(identifier=True)
    email: String(required=True)
    name: String(required=True)
    status: String(default="pending")
    suspended_reason: String()

    def activate(self):
        if self.status != "pending":
            raise ValueError(f"Cannot activate account in '{self.status}' status")
        self.status = "active"

    def suspend(self, reason: str):
        if self.status != "active":
            raise ValueError(f"Cannot suspend account in '{self.status}' status")
        self.status = "suspended"
        self.suspended_reason = reason


@domain.command(part_of="Account")
class RegisterAccount:
    """A request to register a new account."""

    account_id: Identifier(required=True)
    email: String(required=True)
    name: String(required=True)


@domain.command(part_of="Account")
class ActivateAccount:
    """A request to activate a pending account."""

    account_id: Identifier(required=True)


@domain.command(part_of="Account")
class SuspendAccount:
    """A request to suspend an active account."""

    account_id: Identifier(required=True)
    reason: String(required=True)


@domain.command_handler(part_of=Account)
class AccountCommandHandler:
    """Handles the commands that change an Account."""

    @handle(RegisterAccount)
    def handle_register(self, command: RegisterAccount):
        account = Account(
            account_id=command.account_id,
            email=command.email,
            name=command.name,
        )
        domain.repository_for(Account).add(account)
        return account.account_id

    @handle(ActivateAccount)
    def handle_activate(self, command: ActivateAccount):
        account = domain.repository_for(Account).get(command.account_id)
        account.activate()
        domain.repository_for(Account).add(account)

    @handle(SuspendAccount)
    def handle_suspend(self, command: SuspendAccount):
        account = domain.repository_for(Account).get(command.account_id)
        account.suspend(reason=command.reason)
        domain.repository_for(Account).add(account)


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        register_cmd = RegisterAccount(
            account_id="ACC-001",
            email="alice@example.com",
            name="Alice Smith",
        )
        result = domain.process(register_cmd, asynchronous=False)
        print(f"Registered account: {result}")

        activate_cmd = ActivateAccount(account_id="ACC-001")
        domain.process(activate_cmd, asynchronous=False)
        print("Account activated")

        suspend_cmd = SuspendAccount(
            account_id="ACC-001",
            reason="Suspicious activity detected",
        )
        domain.process(suspend_cmd, asynchronous=False)
        print("Account suspended")
