# --8<-- [start:account]
from datetime import date

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    current_domain,
    handle,
)
from protean.exceptions import ValidationError
from protean.fields import auto

domain = Domain(name="ThinHandlersAccounts")


type AccountId = str


class MoneyWithdrawn(Event, part_of="Account"):
    account_id: AccountId
    amount: float
    new_balance: float


class WithdrawMoney(Command, part_of="Account"):
    account_id: AccountId
    amount: float


class Account(Aggregate):
    account_id: AccountId = auto(identifier=True)
    balance: float = 0.0
    overdraft_limit: float = 0.0
    status: str = "active"
    daily_withdrawal_total: float = 0.0
    last_withdrawal_date: date | None = None

    DAILY_WITHDRAWAL_LIMIT = 5000.0

    def withdraw(self, amount: float) -> None:
        """Withdraw money from this account."""
        if self.status != "active":
            raise ValidationError(
                {"status": ["Cannot withdraw from a non-active account"]}
            )

        if amount <= 0:
            raise ValidationError({"amount": ["Withdrawal amount must be positive"]})

        self._check_daily_limit(amount)

        if self.balance - amount < -self.overdraft_limit:
            raise ValidationError({"balance": ["Insufficient funds"]})

        self.balance -= amount
        self._update_daily_total(amount)

        self.raise_(
            MoneyWithdrawn(
                account_id=self.account_id,
                amount=amount,
                new_balance=self.balance,
            )
        )

    def _check_daily_limit(self, amount: float) -> None:
        today = date.today()
        if self.last_withdrawal_date != today:
            self.daily_withdrawal_total = 0.0

        if self.daily_withdrawal_total + amount > self.DAILY_WITHDRAWAL_LIMIT:
            raise ValidationError(
                {
                    "amount": [
                        f"Daily withdrawal limit of {self.DAILY_WITHDRAWAL_LIMIT} exceeded"
                    ]
                }
            )

    def _update_daily_total(self, amount: float) -> None:
        today = date.today()
        if self.last_withdrawal_date != today:
            self.daily_withdrawal_total = amount
        else:
            self.daily_withdrawal_total += amount
        self.last_withdrawal_date = today


# --8<-- [end:account]


# --8<-- [start:handler]
class AccountCommandHandler(CommandHandler, part_of=Account):
    @handle(WithdrawMoney)
    def withdraw(self, command: WithdrawMoney):
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.withdraw(command.amount)
        repo.add(account)


# --8<-- [end:handler]

domain.init()
