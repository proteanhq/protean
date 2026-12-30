# --8<-- [start:bank_account]
from protean import Aggregate, Command, CommandHandler, Domain, Event, apply, handle
from protean.fields import auto
from protean.utils.globals import current_domain

domain = Domain(name="Banking")


type BankAccountId = str


class AccountOpened(Event, part_of="BankAccount"):
    account_id: BankAccountId


class MoneyDeposited(Event, part_of="BankAccount"):
    account_id: BankAccountId
    amount: float


class DepositMoney(Command, part_of="BankAccount"):
    account_id: BankAccountId
    amount: float


class BankAccount(Aggregate, event_sourced=True):
    account_id: BankAccountId = auto(identifier=True)
    balance: float = 0.0

    @classmethod
    def open(cls, account_id: str) -> "BankAccount":
        account = cls(account_id=account_id)
        account.raise_(AccountOpened(account_id=account_id))
        return account

    @apply
    def on_opened(self, event: AccountOpened) -> None:
        self.account_id = event.account_id
        self.balance = 0.0

    @apply
    def on_deposited(self, event: MoneyDeposited) -> None:
        self.balance += event.amount


class BankAccountCommandHandler(CommandHandler, part_of=BankAccount):
    @handle(DepositMoney)
    def deposit(self, command: DepositMoney) -> None:
        repo = current_domain.repository_for(BankAccount)
        account = repo.get(command.account_id)

        account.raise_(
            MoneyDeposited(
                account_id=command.account_id,
                amount=command.amount,
            )
        )
        repo.add(account)


# --8<-- [end:bank_account]

domain.init()
