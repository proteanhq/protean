"""Process commands against an event-sourced bank Account.

Usage:
    from es_aggregate_command_flow import Account, OpenAccount, domain

    domain.init(traverse=False)
    with domain.domain_context():
        domain.process(OpenAccount(account_id="ACC-001", owner_name="Alice", initial_deposit=500.0))  # noqa: E501
"""

from protean import Domain, current_domain, handle, invariant
from protean.core.aggregate import apply
from protean.exceptions import ValidationError
from protean.fields import Decimal, Identifier, String

domain = Domain()
domain.config["command_processing"] = "sync"
domain.config["event_processing"] = "sync"


@domain.event(part_of="Account")
class AccountOpened:
    """An account was opened."""

    account_id: Identifier(required=True)
    owner_name: String(required=True)
    balance: Decimal(precision=19, scale=4, required=True)


@domain.event(part_of="Account")
class MoneyDeposited:
    """Money was deposited into an account."""

    account_id: Identifier(required=True)
    amount: Decimal(precision=19, scale=4, required=True)


@domain.event(part_of="Account")
class MoneyWithdrawn:
    """Money was withdrawn from an account."""

    account_id: Identifier(required=True)
    amount: Decimal(precision=19, scale=4, required=True)


@domain.command(part_of="Account")
class OpenAccount:
    """Open a bank account with an initial deposit."""

    account_id: Identifier(required=True)
    owner_name: String(required=True, max_length=100)
    initial_deposit: Decimal(precision=19, scale=4, required=True)


@domain.command(part_of="Account")
class DepositMoney:
    """Deposit money into an account."""

    account_id: Identifier(required=True)
    amount: Decimal(precision=19, scale=4, required=True)


@domain.command(part_of="Account")
class WithdrawMoney:
    """Withdraw money from an account."""

    account_id: Identifier(required=True)
    amount: Decimal(precision=19, scale=4, required=True)


@domain.aggregate(event_sourced=True)
class Account:
    """A customer's bank account that holds a balance of money."""

    account_id: Identifier(identifier=True)
    owner_name: String(required=True, max_length=100)
    balance: Decimal(precision=19, scale=4, default=0)
    status: String(max_length=20, default="ACTIVE")

    @invariant.post
    def balance_must_not_be_negative(self):
        if self.balance < 0:
            raise ValidationError(
                {"balance": [f"Insufficient funds: balance would be {self.balance}"]}
            )

    @classmethod
    def open(cls, account_id, owner_name, initial_deposit):
        if initial_deposit <= 0:
            raise ValueError("Initial deposit must be positive")
        account = cls(
            account_id=account_id, owner_name=owner_name, balance=initial_deposit
        )
        account.raise_(
            AccountOpened(
                account_id=account_id,
                owner_name=owner_name,
                balance=initial_deposit,
            )
        )
        return account

    def deposit(self, amount):
        if amount <= 0:
            raise ValueError("Deposit amount must be positive")
        self.raise_(MoneyDeposited(account_id=self.account_id, amount=amount))

    def withdraw(self, amount):
        if amount <= 0:
            raise ValueError("Withdrawal amount must be positive")
        if amount > self.balance:
            raise ValueError(
                f"Insufficient funds: balance={self.balance}, requested={amount}"
            )
        self.raise_(MoneyWithdrawn(account_id=self.account_id, amount=amount))

    @apply
    def account_opened(self, event: AccountOpened):
        self.account_id = event.account_id
        self.owner_name = event.owner_name
        self.balance = event.balance
        self.status = "ACTIVE"

    @apply
    def money_deposited(self, event: MoneyDeposited):
        self.balance += event.amount

    @apply
    def money_withdrawn(self, event: MoneyWithdrawn):
        self.balance -= event.amount


@domain.command_handler(part_of=Account)
class AccountCommandHandler:
    """Handles the commands that target an Account."""

    @handle(OpenAccount)
    def handle_open_account(self, command: OpenAccount):
        account = Account.open(
            account_id=command.account_id,
            owner_name=command.owner_name,
            initial_deposit=command.initial_deposit,
        )
        current_domain.repository_for(Account).add(account)

    @handle(DepositMoney)
    def handle_deposit(self, command: DepositMoney):
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.deposit(command.amount)
        repo.add(account)

    @handle(WithdrawMoney)
    def handle_withdraw(self, command: WithdrawMoney):
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.withdraw(command.amount)
        repo.add(account)


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        domain.process(
            OpenAccount(
                account_id="ACC-001",
                owner_name="Alice Smith",
                initial_deposit=1000.00,
            )
        )

        domain.process(DepositMoney(account_id="ACC-001", amount=250.00))

        domain.process(WithdrawMoney(account_id="ACC-001", amount=100.00))

        repo = current_domain.repository_for(Account)
        account = repo.get("ACC-001")
        print(f"Account {account.account_id}")
        print(f"  Owner: {account.owner_name}")
        print(f"  Balance: ${account.balance:.2f}")
        print(f"  Version: {account._version}")
