# Chapter 5: Testing the Ledger

We have been running code manually in scripts and the Protean shell. It is time for proper automated tests. Now we discover Protean's testing DSL, a fluent API that reads like English: "given an Account after these events, process this command."

## The Testing DSL

This chapter's tests use pytest. Install it:

```
pip install pytest
```

The tests live in `fidelis.py`, below the domain elements. Protean's `given()` function starts a test sentence. The top of `fidelis.py` imports it, with `pytest` and `DomainFixture`:

```
# fragment
import pytest

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    apply,
    handle,
    invariant,
)
from protean.exceptions import ValidationError
from protean.fields import Float, Identifier, String
from protean.integrations.pytest import DomainFixture
from protean.testing import given
from protean.utils.globals import current_domain
```

The DSL chains three concepts:

1. **`given(Aggregate, ...events)`**: Set up aggregate history
1. **`.process(Command)`**: Dispatch a command through the full pipeline
1. **Assert** the result, `.accepted`, `.rejected`, `.events`, etc.

## Setting Up Tests

Add two fixtures to `fidelis.py`. The first sets up the domain once with `DomainFixture`, and the second opens a domain context for each test:

```
# fragment
@pytest.fixture(scope="session")
def fidelis_fixture():
    fixture = DomainFixture(domain)
    fixture.setup()
    yield fixture
    fixture.teardown()


@pytest.fixture(autouse=True)
def fidelis_domain(fidelis_fixture):
    with fidelis_fixture.domain_context():
        yield domain
```

Then add reusable event fixtures to `fidelis.py`:

```
# fragment
@pytest.fixture
def account_opened():
    """Pre-built event representing an opened account."""
    return AccountOpened(
        account_id="acc-123",
        account_number="ACC-001",
        holder_name="Alice Johnson",
        opening_deposit=1000.00,
    )


@pytest.fixture
def funded_account(account_opened):
    """Events representing an account with some transaction history."""
    return [
        account_opened,
        DepositMade(account_id="acc-123", amount=500.00, reference="paycheck"),
        DepositMade(account_id="acc-123", amount=200.00, reference="refund"),
    ]
```

## Testing Account Creation

Add each test in this chapter to `fidelis.py`. When no prior events exist, use `given(Account)` with no event arguments:

```
# fragment


def test_open_account():
    result = given(Account).process(
        OpenAccount(
            account_number="ACC-NEW",
            holder_name="Bob Smith",
            opening_deposit=500.00,
        )
    )

    assert result.accepted
    assert AccountOpened in result.events
    assert result.events[AccountOpened].holder_name == "Bob Smith"
    assert result.holder_name == "Bob Smith"
    assert result.balance == 500.00
```

Key assertions:

- **`result.accepted`**: The command was processed successfully.
- **`AccountOpened in result.events`**: The `EventLog` supports `in` for type checking.
- **`result.events[AccountOpened]`**: Access the event instance by type.
- **`result.holder_name`**: The result proxies attribute access to the aggregate, so you can check final state directly.

## Testing with History

When an account already exists, seed the event store with prior events:

```
# fragment
def test_deposit_increases_balance(account_opened):
    result = given(Account, account_opened).process(
        MakeDeposit(account_id="acc-123", amount=500.00, reference="paycheck")
    )

    assert result.accepted
    assert DepositMade in result.events
    assert result.events[DepositMade].amount == 500.00
    assert result.balance == 1500.00  # 1000 + 500
```

`given(Account, account_opened)` tells the DSL: "create an Account by replaying this event, then process the command." The command handler loads the aggregate (which now has a $1,000 balance from the `AccountOpened` event), calls `deposit()`, and persists.

## Testing Rejections

When a command violates a business rule, use `.rejected`:

```
# fragment
def test_overdraft_is_rejected(account_opened):
    result = given(Account, account_opened).process(
        MakeWithdrawal(account_id="acc-123", amount=5000.00)
    )

    assert result.rejected
    assert any("Insufficient funds" in m for m in result.rejection_messages)
    assert len(result.events) == 0
```

- **`result.rejected`**: The command was rejected (a `ValidationError` was raised).
- **`result.rejection_messages`**: A flat list of error strings from the `ValidationError`.
- **`len(result.events) == 0`**: No events were recorded because the command was rejected.

## Multi-Command Chaining

Test an entire lifecycle by chaining `.process()` calls:

```
# fragment
def test_full_account_lifecycle(account_opened):
    result = (
        given(Account, account_opened)
        .process(MakeDeposit(account_id="acc-123", amount=500.00))
        .process(MakeDeposit(account_id="acc-123", amount=200.00))
        .process(MakeWithdrawal(account_id="acc-123", amount=1700.00))
        .process(CloseAccount(account_id="acc-123", reason="Moving abroad"))
    )

    assert result.accepted
    assert result.balance == 0.00
    assert result.status == "CLOSED"
    assert len(result.all_events) == 4  # Deposit + Deposit + Withdrawal + Close
```

Each `.process()` builds on the state left by the previous one. `.events` always reflects the **last** command, while `.all_events` accumulates events across **all** chained commands.

## Testing Invariant Violations

Verify that the "cannot close with balance" invariant works:

```
# fragment
def test_cannot_close_with_balance(funded_account):
    result = given(Account, *funded_account).process(
        CloseAccount(account_id="acc-123", reason="Customer request")
    )

    assert result.rejected
    assert any(
        "Cannot close account with non-zero balance" in m
        for m in result.rejection_messages
    )
```

## Running the Tests

```
$ pytest fidelis.py -v
fidelis.py::test_open_account PASSED
fidelis.py::test_deposit_increases_balance PASSED
fidelis.py::test_overdraft_is_rejected PASSED
fidelis.py::test_full_account_lifecycle PASSED
fidelis.py::test_cannot_close_with_balance PASSED

5 passed in 0.37s
```

## Why Integration Tests?

`given().process()` runs the **full pipeline** by calling `domain.process()`. `domain.process()` routes to the command handler, and the handler loads the aggregate from the event store, calls the domain method, persists the result, and returns. There are no mocks.

This is deliberate. Event-sourced systems derive their state from events. Mocking the event store would defeat the purpose. The testing DSL makes integration tests fast enough (in-memory) and expressive enough (fluent API) that you rarely need unit tests with mocks.

## What We Built

- **`given(Account)`** for testing creation commands.
- **`given(Account, event1, event2)`** for testing with prior history.
- **`.process(Command)`** to dispatch through the full pipeline.
- **`.accepted`** and **`.rejected`** for asserting outcomes.
- **`EventLog`** with `in`, `[]`, `.types`, `.first`, `.last`.
- **Multi-command chaining** with `.process().process()`.
- **`.all_events`** for cross-command event accumulation.
- **`.rejection_messages`** for flat error string access.

That completes Part I. We have a banking ledger with business rules and comprehensive tests. In Part II, we will grow the platform with projections, event handlers, async processing, and cross-aggregate coordination.

## Full Source

fidelis.py after chapter 5

```
"""Chapter 5: Testing the Ledger

This file contains the domain elements and tests for the Fidelis
banking ledger, demonstrating Protean's event-sourced testing DSL.
"""

import pytest

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    apply,
    handle,
    invariant,
)
from protean.exceptions import ValidationError
from protean.fields import Float, Identifier, String
from protean.integrations.pytest import DomainFixture
from protean.testing import given
from protean.utils.globals import current_domain


domain = Domain(name="fidelis")


class AccountOpened(Event, part_of="Account"):
    account_id: Identifier(required=True)
    account_number: String(required=True)
    holder_name: String(required=True)
    opening_deposit: Float(required=True)


class DepositMade(Event, part_of="Account"):
    account_id: Identifier(required=True)
    amount: Float(required=True)
    reference: String()


class WithdrawalMade(Event, part_of="Account"):
    account_id: Identifier(required=True)
    amount: Float(required=True)
    reference: String()


class AccountClosed(Event, part_of="Account"):
    account_id: Identifier(required=True)
    reason: String()


class Account(Aggregate, event_sourced=True):
    account_number: String(max_length=20, required=True)
    holder_name: String(max_length=100, required=True)
    balance: Float(default=0.0)
    status: String(max_length=20, default="ACTIVE")

    @invariant.post
    def balance_must_not_be_negative(self):
        if self.balance is not None and self.balance < 0:
            raise ValidationError(
                {"balance": ["Insufficient funds: balance cannot be negative"]}
            )

    @invariant.post
    def closed_account_must_have_zero_balance(self):
        if self.status == "CLOSED" and self.balance != 0:
            raise ValidationError(
                {"status": ["Cannot close account with non-zero balance"]}
            )

    @classmethod
    def open(cls, account_number: str, holder_name: str, opening_deposit: float):
        account = cls._create_new()
        account.raise_(
            AccountOpened(
                account_id=str(account.id),
                account_number=account_number,
                holder_name=holder_name,
                opening_deposit=opening_deposit,
            )
        )
        return account

    def deposit(self, amount: float, reference: str | None = None) -> None:
        if amount <= 0:
            raise ValidationError({"amount": ["Deposit amount must be positive"]})
        self.raise_(
            DepositMade(account_id=str(self.id), amount=amount, reference=reference)
        )

    def withdraw(self, amount: float, reference: str | None = None) -> None:
        if amount <= 0:
            raise ValidationError({"amount": ["Withdrawal amount must be positive"]})
        self.raise_(
            WithdrawalMade(account_id=str(self.id), amount=amount, reference=reference)
        )

    def close(self, reason: str | None = None) -> None:
        self.raise_(AccountClosed(account_id=str(self.id), reason=reason))

    @apply
    def on_account_opened(self, event: AccountOpened):
        self.id = event.account_id
        self.account_number = event.account_number
        self.holder_name = event.holder_name
        self.balance = event.opening_deposit
        self.status = "ACTIVE"

    @apply
    def on_deposit_made(self, event: DepositMade):
        self.balance += event.amount

    @apply
    def on_withdrawal_made(self, event: WithdrawalMade):
        self.balance -= event.amount

    @apply
    def on_account_closed(self, event: AccountClosed):
        self.status = "CLOSED"


class OpenAccount(Command, part_of=Account):
    account_number: String(required=True)
    holder_name: String(required=True)
    opening_deposit: Float(required=True)


class MakeDeposit(Command, part_of=Account):
    account_id: Identifier(required=True)
    amount: Float(required=True)
    reference: String()


class MakeWithdrawal(Command, part_of=Account):
    account_id: Identifier(required=True)
    amount: Float(required=True)
    reference: String()


class CloseAccount(Command, part_of=Account):
    account_id: Identifier(required=True)
    reason: String()


class AccountCommandHandler(CommandHandler, part_of=Account):
    @handle(OpenAccount)
    def handle_open_account(self, command: OpenAccount):
        account = Account.open(
            account_number=command.account_number,
            holder_name=command.holder_name,
            opening_deposit=command.opening_deposit,
        )
        current_domain.repository_for(Account).add(account)
        return str(account.id)

    @handle(MakeDeposit)
    def handle_make_deposit(self, command: MakeDeposit):
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.deposit(command.amount, reference=command.reference)
        repo.add(account)

    @handle(MakeWithdrawal)
    def handle_make_withdrawal(self, command: MakeWithdrawal):
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.withdraw(command.amount, reference=command.reference)
        repo.add(account)

    @handle(CloseAccount)
    def handle_close_account(self, command: CloseAccount):
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.close(reason=command.reason)
        repo.add(account)


@pytest.fixture(scope="session")
def fidelis_fixture():
    fixture = DomainFixture(domain)
    fixture.setup()
    yield fixture
    fixture.teardown()


@pytest.fixture(autouse=True)
def fidelis_domain(fidelis_fixture):
    with fidelis_fixture.domain_context():
        yield domain


@pytest.fixture
def account_opened():
    """Pre-built event representing an opened account."""
    return AccountOpened(
        account_id="acc-123",
        account_number="ACC-001",
        holder_name="Alice Johnson",
        opening_deposit=1000.00,
    )


@pytest.fixture
def funded_account(account_opened):
    """Events representing an account with some transaction history."""
    return [
        account_opened,
        DepositMade(account_id="acc-123", amount=500.00, reference="paycheck"),
        DepositMade(account_id="acc-123", amount=200.00, reference="refund"),
    ]




def test_open_account():
    result = given(Account).process(
        OpenAccount(
            account_number="ACC-NEW",
            holder_name="Bob Smith",
            opening_deposit=500.00,
        )
    )

    assert result.accepted
    assert AccountOpened in result.events
    assert result.events[AccountOpened].holder_name == "Bob Smith"
    assert result.holder_name == "Bob Smith"
    assert result.balance == 500.00


def test_deposit_increases_balance(account_opened):
    result = given(Account, account_opened).process(
        MakeDeposit(account_id="acc-123", amount=500.00, reference="paycheck")
    )

    assert result.accepted
    assert DepositMade in result.events
    assert result.events[DepositMade].amount == 500.00
    assert result.balance == 1500.00  # 1000 + 500


def test_overdraft_is_rejected(account_opened):
    result = given(Account, account_opened).process(
        MakeWithdrawal(account_id="acc-123", amount=5000.00)
    )

    assert result.rejected
    assert any("Insufficient funds" in m for m in result.rejection_messages)
    assert len(result.events) == 0


def test_full_account_lifecycle(account_opened):
    result = (
        given(Account, account_opened)
        .process(MakeDeposit(account_id="acc-123", amount=500.00))
        .process(MakeDeposit(account_id="acc-123", amount=200.00))
        .process(MakeWithdrawal(account_id="acc-123", amount=1700.00))
        .process(CloseAccount(account_id="acc-123", reason="Moving abroad"))
    )

    assert result.accepted
    assert result.balance == 0.00
    assert result.status == "CLOSED"
    assert len(result.all_events) == 4  # Deposit + Deposit + Withdrawal + Close


def test_cannot_close_with_balance(funded_account):
    result = given(Account, *funded_account).process(
        CloseAccount(account_id="acc-123", reason="Customer request")
    )

    assert result.rejected
    assert any(
        "Cannot close account with non-zero balance" in m
        for m in result.rejection_messages
    )
```

## Next

[Chapter 6: The Account Dashboard →](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/06-account-dashboard/index.md)
