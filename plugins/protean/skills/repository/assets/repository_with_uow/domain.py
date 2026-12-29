"""Group repository changes in a unit of work outside a command handler.

Usage:
    with UnitOfWork():
        repo = domain.repository_for(Account)
        account = repo.get("ACC-001")
        account.deposit(Decimal("500.00"))
        repo.add(account)
    # The changes commit when the `with` block exits.
"""

from decimal import Decimal

from protean import Aggregate, Command, CommandHandler, Domain, handle
from protean.core.unit_of_work import UnitOfWork
from protean.fields import auto, field

domain = Domain()


class Account(Aggregate):
    """A customer's bank account."""

    account_id: str = auto(identifier=True)
    holder_name: str = field(max_length=100)
    balance: Decimal = field(precision=19, scale=4, default=Decimal(0))
    status: str = field(max_length=20, default="active")

    def deposit(self, amount: Decimal):
        if amount <= 0:
            raise ValueError("Deposit amount must be positive")
        self.balance += amount

    def withdraw(self, amount: Decimal):
        if amount <= 0:
            raise ValueError("Withdrawal amount must be positive")
        if amount > self.balance:
            raise ValueError("Insufficient funds")
        self.balance -= amount

    def close(self):
        if self.balance != 0:
            raise ValueError("Account must have zero balance to close")
        self.status = "closed"


class OpenAccount(Command, part_of="Account"):
    """A request to open a bank account."""

    account_id: str
    holder_name: str = field(max_length=100)
    initial_deposit: Decimal = field(precision=19, scale=4, default=Decimal(0))


class AccountCommandHandler(CommandHandler, part_of=Account):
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


domain.init()


if __name__ == "__main__":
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
            account.deposit(Decimal("500.00"))
            repo.add(account)

        repo = domain.repository_for(Account)
        account = repo.get("ACC-001")
        print(f"Balance after deposit: {account.balance}")
