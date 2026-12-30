"""Chapter 11: Chaining Upcasters

A later schema change adds a ``currency`` field to ``DepositMade``. The
event moves to version 3, and a second upcaster takes v2 payloads to v3.
A stored v1 event passes through both upcasters on replay.
"""

from protean import Aggregate, Domain, Event, Upcaster, apply
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="fidelis")


type AccountId = str


class AccountOpened(Event, part_of="Account"):
    account_id: AccountId
    holder_name: str
    opening_deposit: float


# --8<-- [start:deposit_made_v3]
class DepositMade(Event, part_of="Account"):
    __version__ = 3

    account_id: AccountId
    amount: float
    source_type: str = "unknown"
    currency: str = "USD"  # NEW in v3
    reference: str | None = None


# --8<-- [end:deposit_made_v3]
class Account(Aggregate, event_sourced=True):
    account_id: AccountId = auto(identifier=True)
    holder_name: str = field(max_length=100)
    balance: float = 0.0
    currency: str | None = field(max_length=3, default=None)
    last_source_type: str | None = field(max_length=20, default=None)

    @classmethod
    def open(cls, holder_name: str, opening_deposit: float):
        account = cls._create_new()
        account.raise_(
            AccountOpened(
                account_id=str(account.account_id),
                holder_name=holder_name,
                opening_deposit=opening_deposit,
            )
        )
        return account

    def deposit(self, amount: float, source_type: str, currency: str) -> None:
        self.raise_(
            DepositMade(
                account_id=str(self.account_id),
                amount=amount,
                source_type=source_type,
                currency=currency,
            )
        )

    @apply
    def on_account_opened(self, event: AccountOpened):
        self.account_id = event.account_id
        self.holder_name = event.holder_name
        self.balance = event.opening_deposit

    @apply
    def on_deposit_made(self, event: DepositMade):
        self.balance += event.amount
        self.currency = event.currency
        self.last_source_type = event.source_type


class UpcastDepositV1ToV2(
    Upcaster,
    event_type=DepositMade,
    from_version=1,
    to_version=2,
):
    def upcast(self, data: dict) -> dict:
        data["source_type"] = "unknown"
        return data


# --8<-- [start:upcaster_v2_to_v3]
class UpcastDepositV2ToV3(
    Upcaster,
    event_type=DepositMade,
    from_version=2,
    to_version=3,
):
    def upcast(self, data: dict) -> dict:
        data["currency"] = "USD"
        return data


# --8<-- [end:upcaster_v2_to_v3]
domain.init()

if __name__ == "__main__":
    with domain.domain_context():
        repo = current_domain.repository_for(Account)

        account = Account.open(holder_name="Alice Johnson", opening_deposit=1000.00)
        account.deposit(250.00, source_type="bank_transfer", currency="EUR")
        repo.add(account)

        account = repo.get(account.account_id)
        print(f"Balance: {account.balance:.2f} {account.currency}")
        assert account.currency == "EUR"
        print("All checks passed!")
