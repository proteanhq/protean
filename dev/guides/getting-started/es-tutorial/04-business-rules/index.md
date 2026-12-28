# Chapter 4: Business Rules That Never Break

Chapter 2's `withdraw()` rejects a $200 withdrawal from an account with $100, because it checks the balance before it raises the event. That check lives in one method. The next method that lowers the balance, such as a fee or an account closure, has to repeat it, and a method that leaves it out lets the account go negative.

Now we add **invariants**, rules that are checked *after* every state mutation, so the aggregate stays valid whichever method changed it.

## The Problem with Method-Level Validation

In Chapter 2, our `withdraw()` method checked `if amount > self.balance` before it called `raise_()`. The check protects `withdraw()` only. Every other method that changes the balance needs its own copy of the check.

Invariants check the aggregate's state **after** the `@apply` handler has changed it, whichever method raised the event. In this chapter, `withdraw()` drops its balance check, and an invariant takes its place.

## Post-Invariants

Add two invariants to the `Account` aggregate:

```
# fragment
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
```

Here is how they work:

1. When `raise_()` is called on an event-sourced aggregate, Protean:

   - Records the event
   - Calls the matching `@apply` handler (state is mutated)
   - Runs all `@invariant.post` methods
   - If any invariant raises `ValidationError`, the event is rejected: it is not recorded, the version does not move, and the field changes the handler made are undone

1. **`balance_must_not_be_negative`** ensures no operation can leave the account with a negative balance. We no longer need the manual check in `withdraw()`, because the invariant now handles it.

1. **`closed_account_must_have_zero_balance`** ensures an account cannot be closed while funds remain. This rule would be difficult to enforce with method-level checks alone because it spans two fields (`status` and `balance`).

## Closing an Account

We also add an `AccountClosed` event and a `close()` method:

```
# fragment
class AccountClosed(Event, part_of="Account"):
    account_id: Identifier(required=True)
    reason: String()
```

```
# fragment
    def close(self, reason: str | None = None) -> None:
        self.raise_(
            AccountClosed(
                account_id=str(self.id),
                reason=reason,
            )
        )
```

And the corresponding `@apply` handler:

```
# fragment
    @apply
    def on_account_closed(self, event: AccountClosed):
        self.status = "CLOSED"
```

## Invariants in Action

Let's exercise both invariants:

```
# fragment
if __name__ == "__main__":
    with domain.domain_context():
        # Open an account with $100
        account_id = domain.process(
            OpenAccount(
                account_number="ACC-001",
                holder_name="Alice Johnson",
                opening_deposit=100.00,
            )
        )
        print(f"Account opened: {account_id}")

        # Try to withdraw $200 — the invariant will catch this
        try:
            domain.process(MakeWithdrawal(account_id=account_id, amount=200.00))
        except ValidationError as e:
            print(f"Overdraft rejected: {e.messages}")

        # Try to close with a non-zero balance — invariant catches this too
        try:
            domain.process(
                CloseAccount(account_id=account_id, reason="Customer request")
            )
        except ValidationError as e:
            print(f"Close rejected: {e.messages}")

        # Withdraw all funds first, then close
        domain.process(MakeWithdrawal(account_id=account_id, amount=100.00))
        domain.process(CloseAccount(account_id=account_id, reason="Customer request"))

        repo = domain.repository_for(Account)
        account = repo.get(account_id)
        print(f"\nAccount status: {account.status}")
        print(f"Balance: ${account.balance:.2f}")

        assert account.status == "CLOSED"
        assert account.balance == 0.0
        print("\nAll checks passed!")
```

Run it:

```
$ python fidelis.py
Account opened: fb1e571b-165e-43de-bec8-c1fb5d9961eb
Overdraft rejected: {'balance': ['Insufficient funds: balance cannot be negative']}
Close rejected: {'status': ['Cannot close account with non-zero balance']}

Account status: CLOSED
Balance: $0.00

All checks passed!
```

Protean also logs each rejected command to standard error, as a warning and an error with a traceback. The block above shows only what the script prints.

The overdraft attempt was caught by `balance_must_not_be_negative`, the `@apply` handler reduced the balance to -$100, the invariant detected the violation, and Protean rejected the event.

The close attempt was caught by `closed_account_must_have_zero_balance`: The `@apply` handler set `status = "CLOSED"`, but the invariant saw the balance was still $100 and rejected the transition.

## Why Invariants Are Better

Invariants have important advantages over method-level checks:

| Method-Level Checks               | Invariants                       |
| --------------------------------- | -------------------------------- |
| Run before the event              | Run after the `@apply` handler   |
| Check preconditions               | Validate postconditions          |
| Can be bypassed by new code paths | Always enforced, every time      |
| Must be duplicated across methods | Defined once, applied everywhere |

Neither kind of check runs between two events of a replay. When Protean rebuilds an aggregate from its stored events, it runs the `@apply` handlers. After the last event, it runs every post-invariant once on the rebuilt state.

Always Valid

Post-invariants guarantee that the aggregate is in a valid state after every single event. This is the "always valid" principle. There is no window where the aggregate exists in an invalid state.

## What We Built

- **Post-invariants** with `@invariant.post` that validate state after every `@apply` handler.
- **`balance_must_not_be_negative`**: Prevents overdrafts at the aggregate level.
- **`closed_account_must_have_zero_balance`**: Enforces a multi-field business rule.
- An **AccountClosed** event and `close()` method.
- Confidence that business rules are **always enforced**, regardless of how the aggregate is modified.

Next, we will write proper automated tests using Protean's fluent testing DSL.

## Full Source

fidelis.py after chapter 4

```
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
            DepositMade(
                account_id=str(self.id),
                amount=amount,
                reference=reference,
            )
        )

    def withdraw(self, amount: float, reference: str | None = None) -> None:
        if amount <= 0:
            raise ValidationError({"amount": ["Withdrawal amount must be positive"]})
        self.raise_(
            WithdrawalMade(
                account_id=str(self.id),
                amount=amount,
                reference=reference,
            )
        )

    def close(self, reason: str | None = None) -> None:
        self.raise_(
            AccountClosed(
                account_id=str(self.id),
                reason=reason,
            )
        )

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


domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"
domain.config["logging"]["level"] = "WARNING"
domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        # Open an account with $100
        account_id = domain.process(
            OpenAccount(
                account_number="ACC-001",
                holder_name="Alice Johnson",
                opening_deposit=100.00,
            )
        )
        print(f"Account opened: {account_id}")

        # Try to withdraw $200 — the invariant will catch this
        try:
            domain.process(MakeWithdrawal(account_id=account_id, amount=200.00))
        except ValidationError as e:
            print(f"Overdraft rejected: {e.messages}")

        # Try to close with a non-zero balance — invariant catches this too
        try:
            domain.process(
                CloseAccount(account_id=account_id, reason="Customer request")
            )
        except ValidationError as e:
            print(f"Close rejected: {e.messages}")

        # Withdraw all funds first, then close
        domain.process(MakeWithdrawal(account_id=account_id, amount=100.00))
        domain.process(CloseAccount(account_id=account_id, reason="Customer request"))

        repo = domain.repository_for(Account)
        account = repo.get(account_id)
        print(f"\nAccount status: {account.status}")
        print(f"Balance: ${account.balance:.2f}")

        assert account.status == "CLOSED"
        assert account.balance == 0.0
        print("\nAll checks passed!")
```

## Next

[Chapter 5: Testing the Ledger →](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/05-testing-the-ledger/index.md)
