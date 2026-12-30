# Chapter 1: The Faithful Ledger

We create the foundation of our digital banking platform, **Fidelis**. By the end, we will have an event-sourced `Account` aggregate that records every state change as an immutable event. The aggregate reconstructs its balance by replaying those events.

A bank cannot store the current balance and overwrite it on every transaction. Every deposit, every withdrawal is a **fact** that happened, and facts cannot be undone. With Event Sourcing, we store the events that produced the state instead of storing the state itself.

## Setting Up

Create a new directory for the project and install Protean:

```
mkdir fidelis
cd fidelis
pip install "protean[shell]"
```

Create a file called `fidelis.py`. Every Protean application begins with a **Domain**:

```
# fragment
from protean import Aggregate, Domain, Event, apply
from protean.fields import auto, field

domain = Domain(name="fidelis")
```

Protean ships with in-memory adapters for databases, brokers, and event stores, so we can focus entirely on domain modeling without setting up any infrastructure.

## Defining the AccountOpened Event

In Event Sourcing, we define what **happened** before we define the aggregate. Our first event records the fact that an account was opened:

```
# fragment
type AccountId = str


class AccountOpened(Event, part_of="Account"):
    account_id: AccountId
    account_number: str
    holder_name: str
    opening_deposit: float
```

Events are past-tense descriptions of facts. `AccountOpened` captures everything we need to know about the account's creation: who opened it, what number it was assigned, and how much was deposited.

`type AccountId = str` names the type of an account's identity. An `AccountId` is a string. Every field that holds an account's identity is annotated with it, as `account_id` is here.

## Defining the Account Aggregate

Now let's define the `Account` aggregate with `event_sourced=True`:

```
# fragment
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
```

There is a lot happening here. Let's break it down:

- **`event_sourced=True`** tells Protean this aggregate derives its state from events, not from a database row.
- **`auto(identifier=True)`** makes `account_id` the identifier of an `Account`. Protean generates a UUID for it when it creates the aggregate. See [Identity](https://docs.proteanhq.com/dev/guides/domain-definition/identity/index.md) for the other ways to declare an identifier.
- **`Account.open()`** is a class-level factory method. It calls `_create_new()` to create a blank aggregate, then calls `raise_()` to emit the creation event. The blank aggregate holds an auto-generated identity and the defaults of `balance` and `status`.
- **`raise_()`** does two things for event-sourced aggregates: it records the event, and it immediately calls the matching `@apply` handler to mutate the aggregate's state.
- **`@apply`** marks `on_account_opened` as the handler for `AccountOpened` events. This method is the **single source of truth** for how this event type changes the aggregate. It runs both during live operations (when `raise_()` is called) and during replay (when the aggregate is loaded from the event store).

The Golden Rule

In an event-sourced aggregate, **never set fields directly** outside of `@apply` handlers. Every state change starts with a call to `raise_()`, which then calls the `@apply` handler. This guarantees that replaying events produces identical state.

## Creating an Account

Let's create an account and persist it:

```
# fragment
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
```

Two important things happen:

1. **`repo.add(account)`** does not write a row to a database. It writes the `AccountOpened` event to the **event store**. An append-only log of everything that has ever happened.
1. **`repo.get(account.account_id)`** does not read a row. It fetches all events for this account from the event store and replays them through the `@apply` handlers to reconstruct the current state.

Run it:

```
$ python fidelis.py
Created: Alice Johnson (ACC-001)
ID: 5eb04301-f191-4bca-9e49-8e5a948f07f6
Balance: $1000.00

Retrieved: Alice Johnson
Balance: $1000.00
Version: 0

All checks passed!
```

The balance was not stored anywhere. It was derived from the single `AccountOpened` event. The `_version` starts at `0`, corresponding to the first event.

## Exploring in the Shell

Protean includes an interactive shell that pre-loads your domain:

```
$ protean shell --domain fidelis
```

Inside the shell, you can create accounts, make transactions, and inspect the event store interactively:

```
>>> account = Account.open("ACC-002", "Bob Smith", 500.00)
>>> account.balance
500.0
>>> repo = domain.repository_for(Account)
>>> repo.add(account)
>>> loaded = repo.get(account.account_id)
>>> loaded.balance
500.0
```

## What We Built

- A **Domain** named "fidelis", the registry that holds our domain elements.
- An **AccountOpened** event describing the fact of account creation.
- An event-sourced **Account** aggregate with an `@apply` handler.
- A factory method that uses `_create_new()` and `raise_()`.
- **Persisted** the account by writing events and **retrieved** it by replaying them.

All of this ran in-memory with no infrastructure. In the next chapter, we will add deposits and withdrawals, multiple events flowing through a single aggregate.

## Full Source

fidelis.py after chapter 1

```
from protean import Aggregate, Domain, Event, apply
from protean.fields import auto, field

domain = Domain(name="fidelis")


type AccountId = str


class AccountOpened(Event, part_of="Account"):
    account_id: AccountId
    account_number: str
    holder_name: str
    opening_deposit: float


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


domain.init()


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
```

## Next

[Chapter 2: Deposits and Withdrawals →](https://docs.proteanhq.com/dev/tutorials/fidelis/02-deposits-and-withdrawals/index.md)
