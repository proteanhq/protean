# --8<-- [start:full]
# --8<-- [start:domain]
from protean import Aggregate, Domain, Event, apply
from protean.fields import auto, field

domain = Domain(name="fidelis")
# --8<-- [end:domain]


# --8<-- [start:event]
type AccountId = str


class AccountOpened(Event, part_of="Account"):
    account_id: AccountId
    account_number: str
    holder_name: str
    opening_deposit: float


# --8<-- [end:event]
# --8<-- [start:aggregate]
class Account(Aggregate, event_sourced=True):
    account_id: AccountId = auto(identifier=True)
    account_number: str = field(max_length=20)
    holder_name: str = field(max_length=100)
    balance: float = 0.0
    status: str = field(max_length=20, default="ACTIVE")

    @classmethod
    def open(cls, account_number: str, holder_name: str, opening_deposit: float):
        account = cls._create_new()
        account.raise_(
            AccountOpened(
                account_id=str(account.account_id),
                account_number=account_number,
                holder_name=holder_name,
                opening_deposit=opening_deposit,
            )
        )
        return account

    @apply
    def on_account_opened(self, event: AccountOpened):
        self.account_id = event.account_id
        self.account_number = event.account_number
        self.holder_name = event.holder_name
        self.balance = event.opening_deposit
        self.status = "ACTIVE"


# --8<-- [end:aggregate]
domain.init()


# --8<-- [start:usage]
if __name__ == "__main__":
    with domain.domain_context():
        # Create an account using the factory method
        account = Account.open(
            account_number="ACC-001",
            holder_name="Alice Johnson",
            opening_deposit=1000.00,
        )
        print(f"Created: {account.holder_name} ({account.account_number})")
        print(f"ID: {account.account_id}")
        print(f"Balance: ${account.balance:.2f}")

        # Persist it — this writes the AccountOpened event to the event store
        repo = domain.repository_for(Account)
        repo.add(account)

        # Retrieve it — this replays events from the event store
        loaded = repo.get(account.account_id)
        print(f"\nRetrieved: {loaded.holder_name}")
        print(f"Balance: ${loaded.balance:.2f}")
        print(f"Version: {loaded._version}")

        # Verify
        assert loaded.holder_name == "Alice Johnson"
        assert loaded.balance == 1000.00
        assert loaded.status == "ACTIVE"
        print("\nAll checks passed!")
# --8<-- [end:usage]
# --8<-- [end:full]
