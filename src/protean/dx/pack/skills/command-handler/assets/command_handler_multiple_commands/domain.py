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

from protean import Aggregate, Command, CommandHandler, Domain, handle
from protean.fields import auto, field

domain = Domain()


class Account(Aggregate):
    """An account a user signs in with."""

    account_id: str = auto(identifier=True)
    email: str = field(max_length=254)
    name: str = field(max_length=100)
    status: str = field(max_length=20, default="pending")
    suspended_reason: str | None = field(max_length=200, default=None)

    def activate(self):
        if self.status != "pending":
            raise ValueError(f"Cannot activate account in '{self.status}' status")
        self.status = "active"

    def suspend(self, reason: str):
        if self.status != "active":
            raise ValueError(f"Cannot suspend account in '{self.status}' status")
        self.status = "suspended"
        self.suspended_reason = reason


class RegisterAccount(Command, part_of="Account"):
    """A request to register a new account."""

    account_id: str
    email: str = field(max_length=254)
    name: str = field(max_length=100)


class ActivateAccount(Command, part_of="Account"):
    """A request to activate a pending account."""

    account_id: str


class SuspendAccount(Command, part_of="Account"):
    """A request to suspend an active account."""

    account_id: str
    reason: str = field(max_length=200)


class AccountCommandHandler(CommandHandler, part_of=Account):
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


domain.init()


if __name__ == "__main__":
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
