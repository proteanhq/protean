"""Group repository changes in a unit of work outside a command handler.

Usage:
    with UnitOfWork():
        repo = domain.repository_for(Account)
        account = repo.get("ACC-001")
        account.deposit(D("500.00"))
        repo.add(account)
    # The changes commit when the `with` block exits.
"""

from decimal import Decimal as D

from protean import Domain, handle
from protean.core.unit_of_work import UnitOfWork
from protean.fields import Decimal, Identifier, String

domain = Domain()


@domain.aggregate
class Account:
    """A customer's bank account."""

    account_id: Identifier(identifier=True)
    holder_name: String(required=True)
    balance: Decimal(precision=19, scale=4, default=0)
    status: String(default="active")

    def deposit(self, amount: D):
        if amount <= 0:
            raise ValueError("Deposit amount must be positive")
        self.balance += amount

    def withdraw(self, amount: D):
        if amount <= 0:
            raise ValueError("Withdrawal amount must be positive")
        if amount > self.balance:
            raise ValueError("Insufficient funds")
        self.balance -= amount

    def close(self):
        if self.balance != 0:
            raise ValueError("Account must have zero balance to close")
        self.status = "closed"


@domain.command(part_of="Account")
class OpenAccount:
    """A request to open a bank account."""

    account_id: Identifier(required=True)
    holder_name: String(required=True)
    initial_deposit: Decimal(precision=19, scale=4, default=0)


@domain.command_handler(part_of=Account)
class AccountCommandHandler:
    """Handles the commands that change an Account."""

    @handle(OpenAccount)
    def handle_open_account(self, command: OpenAccount):
        account = Account(
            account_id=command.account_id,
            holder_name=command.holder_name,
        )
        if command.initial_deposit > 0:
            account.deposit(command.initial_deposit)

        domain.repository_for(Account).add(account)
        return account.account_id


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        cmd = OpenAccount(
            account_id="ACC-001",
            holder_name="Alice",
            initial_deposit=1000.0,
        )
        result = domain.process(cmd, asynchronous=False)
        print(f"Account opened: {result}")

        with UnitOfWork():
            repo = domain.repository_for(Account)
            account = repo.get("ACC-001")
            account.deposit(D("500.00"))
            repo.add(account)

        repo = domain.repository_for(Account)
        account = repo.get("ACC-001")
        print(f"Balance after deposit: {account.balance}")
