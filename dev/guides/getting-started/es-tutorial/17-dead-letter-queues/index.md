# Chapter 17: Handling Failures with Dead Letter Queues

A production bug in the `ComplianceAlertHandler` makes it crash with an `AttributeError` on deposits that carry no `reference`. The handler checks `event.reference.startswith("WIRE-")`, and `reference` is `None` on those deposits. The handler exhausts its retry attempts and the messages pile up in the **dead-letter queue** (DLQ).

When a handler keeps failing, Protean moves the message to a dead letter queue. Now we walk through the workflow around that: finding those messages, working out what went wrong, and getting them processed.

## How DLQ Works

When a `StreamSubscription` handler raises an exception:

1. The subscription tries the message up to `max_retries` times in total, counting the first attempt (default: 3)
1. It waits `retry_delay_seconds` between attempts (default: 1 second)
1. After the last failed attempt, the message moves to the **DLQ stream**
1. The subscription goes on to the next message

A handler that sets `sequential_by` is the exception to step 4. There a failing message halts its partition, and an operator skips it or moves it to the DLQ by hand. See the "Halt on poison" guarantee in [How the consumer enforces ordering](https://docs.proteanhq.com/dev/reference/server/sequential-by/#how-the-consumer-enforces-ordering).

The DLQ keeps the original payload, the consumer group, the retry count, and the time of the failure.

## Reproducing the Failure

The `ComplianceAlertHandler` in this chapter's code carries the bug:

```
# fragment
class ComplianceAlertHandler(EventHandler, part_of=Account):
    @handle(DepositMade)
    def on_large_deposit(self, event: DepositMade):
        # The bug: ``reference`` is None on a deposit made without one.
        if event.reference.startswith("WIRE-") and event.amount >= 10000:
            print(f"  [COMPLIANCE] Large wire: ${event.amount:.2f}")
```

Save the Full Source below as `fidelis.py`. It opens an account and makes two deposits without a reference:

```
$ python fidelis.py
Account opened: 2a7ed6ae-4b22-4d72-a466-8727b116c1af
Deposit of $12000.00 made
Deposit of $15000.00 made
```

Start the server. It hands both `DepositMade` events to the `ComplianceAlertHandler`, which fails on each:

```
$ protean server --domain=fidelis
```

The server's log holds the handler's exception for each attempt:

```
  File "fidelis.py", line 168, in on_large_deposit
    if event.reference.startswith("WIRE-") and event.amount >= 10000:
       ^^^^^^^^^^^^^^^^^^^^^^^^^^
AttributeError: 'NoneType' object has no attribute 'startswith'
```

After the third attempt it logs that it moved the message to the DLQ:

```
[warning  ] Message 1797911146711-0 exhausted retries (3 attempts), moving to DLQ
```

## Discovering the Problem

In another terminal:

```
$ protean dlq list --domain=fidelis
┏━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━┓
┃ DLQ ID          ┃ Subscription     ┃ Consumer Group                 ┃ Failure Reason ┃ Failed At           ┃ Retries ┃
┡━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━┩
│ 1797911146744-0 │ fidelis::account │ fidelis.ComplianceAlertHandler │ unknown        │ 2026-12-22 03:45:46 │       3 │
│ 1797911146741-0 │ fidelis::account │ fidelis.ComplianceAlertHandler │ unknown        │ 2026-12-22 03:45:46 │       3 │
└─────────────────┴──────────────────┴────────────────────────────────┴────────────────┴─────────────────────┴─────────┘

2 DLQ message(s) found.
```

The Failure Reason column reads `unknown` because a stream subscription does not record the exception in the DLQ entry. The exception text is in the server's log, as shown above.

You can filter by subscription:

```
$ protean dlq list --subscription=fidelis::account --domain=fidelis
```

## Inspecting a Failed Message

Use a DLQ ID from your own list:

```
$ protean dlq inspect 1797911146741-0 --domain=fidelis
DLQ ID:          1797911146741-0
Original ID:     1797911146711-0
Stream:          fidelis::account
Consumer Group:  fidelis.ComplianceAlertHandler
DLQ Stream:      fidelis::account:dlq
Failure Reason:  unknown
Failed At:       2026-12-22 03:45:46
Retry Count:     3

Payload:
{
  "data": {
    "amount": 12000.0,
    "reference": null,
    "account_id": "2a7ed6ae-4b22-4d72-a466-8727b116c1af"
  },
  "metadata": {
    "headers": {
      "id": "fidelis::account-2a7ed6ae-4b22-4d72-a466-8727b116c1af-1",
      "time": "2026-12-22T03:45:45.854155+00:00",
      "type": "Fidelis.DepositMade.v1",
      "stream": "fidelis::account-2a7ed6ae-4b22-4d72-a466-8727b116c1af",
      "traceparent": null,
      "idempotency_key": null,
      "deadline": null
    },
    "envelope": {
      "specversion": "1.0",
      "checksum": "13b8b39a100eabcf82fec312afa249ab3eeb857e0a0f9cb4d8c6b85c7322ffbf"
    },
    "domain": {
      "fqn": "__main__.DepositMade",
      "kind": "EVENT",
      "origin_stream": null,
      "stream_category": "fidelis::account",
      "version": 1,
      "sequence_id": "1",
      "asynchronous": true,
      "expected_version": 0,
      "priority": 0,
      "correlation_id": "8e6109abecfc48c0b4bfb0078ebd7f05",
      "causation_id": "e30c66ab-8bd4-4074-8b17-db5b96c901ba"
    },
    "event_store": {
      "global_position": 4,
      "position": 1
    },
    "extensions": {}
  }
}
```

The inspection and the server's log together diagnose the issue:

- The server's log names the exception (`AttributeError`) and the line that raised it.
- The **Consumer Group** (`fidelis.ComplianceAlertHandler`) names the handler that failed.
- The **payload** shows the exact message: `"reference": null`.

## Fixing and Replaying

Fix the handler so it accepts a deposit without a reference:

```
# fragment
if (event.reference or "").startswith("WIRE-") and event.amount >= 10000:
    print(f"  [COMPLIANCE] Large wire: ${event.amount:.2f}")
```

Restart the server so it loads the fixed code. Then replay the messages:

```
# Replay a single message
$ protean dlq replay 1797911146741-0 --domain=fidelis
Replayed message '1797911146741-0' to stream 'fidelis::account'.

# Replay all failed messages for a subscription
$ protean dlq replay-all --subscription=fidelis::account --domain=fidelis
Replay all DLQ messages for subscription 'fidelis::account'? [y/N]: y
Replayed 1 message(s) to stream 'fidelis::account'.
```

Replaying puts the message back on the original stream. The handler (now fixed) processes it normally.

## Purging Unrecoverable Messages

If messages cannot be fixed (e.g., they reference deleted data), purge them instead of replaying them:

```
$ protean dlq purge --subscription=fidelis::account --domain=fidelis
Purge all DLQ messages for subscription 'fidelis::account'? This cannot be undone. [y/N]: y
Purged 2 message(s) from DLQ.
```

Warning

`purge` permanently removes messages. Use it only when you are certain the messages are unrecoverable or no longer relevant.

## Verifying Recovery

```
$ protean dlq list --domain=fidelis
No DLQ messages found.
```

## The Fix-and-Replay Cycle

This pattern will become your standard operating procedure:

1. **Discover**: `protean dlq list` finds failed messages
1. **Inspect**: `protean dlq inspect` reveals the cause
1. **Fix**: Update handler code and redeploy
1. **Replay**: `protean dlq replay-all` reprocesses the messages
1. **Verify**: `protean dlq list` confirms the DLQ is empty

## DLQ Configuration

The DLQ is configured in `domain.toml`:

```
[server.stream_subscription]
max_retries = 3          # Attempts in total, counting the first
retry_delay_seconds = 1  # Fixed delay between attempts
enable_dlq = true        # Enable dead-letter queue
```

Setting `enable_dlq = false` means failed messages are dropped after exhausting retries. This is almost never what you want in production.

## What We Built

- The **fix-and-replay cycle** for production incident response.
- **`protean dlq list`**: Discover failed messages.
- **`protean dlq inspect`**: Diagnose the root cause.
- **`protean dlq replay`** and **`replay-all`** reprocess messages after you fix the cause.
- **`protean dlq purge`**: Discard unrecoverable messages.
- DLQ configuration for retries and the delay between them.

Next, we set up proactive monitoring to catch problems before they fill the DLQ.

## Full Source

fidelis.py after chapter 17

```
"""Chapter 17: Dead Letter Queues

``ComplianceAlertHandler`` fails on a deposit that has no reference. When the
server runs it, the stream subscription retries the deposit and then moves it
to the dead letter queue (DLQ). The ``protean dlq`` commands list, inspect,
replay and purge the messages in the DLQ:

    protean dlq list --domain=fidelis
    protean dlq inspect <dlq-id> --domain=fidelis
    protean dlq replay <dlq-id> --domain=fidelis
    protean dlq purge --subscription=fidelis::account --domain=fidelis
"""

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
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


class ComplianceAlertHandler(EventHandler, part_of=Account):
    @handle(DepositMade)
    def on_large_deposit(self, event: DepositMade):
        # The bug: ``reference`` is None on a deposit made without one.
        if event.reference.startswith("WIRE-") and event.amount >= 10000:
            print(f"  [COMPLIANCE] Large wire: ${event.amount:.2f}")


domain.config["logging"]["level"] = "WARNING"
domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        # Handle the commands now, so the account exists before the deposit.
        # The server handles the events.
        account_id = domain.process(
            OpenAccount(
                account_number="ACC-7742",
                holder_name="Alice Johnson",
                opening_deposit=1000.00,
            ),
            asynchronous=False,
        )
        print(f"Account opened: {account_id}")

        # Neither deposit carries a reference
        for amount in (12000.00, 15000.00):
            domain.process(
                MakeDeposit(account_id=account_id, amount=amount),
                asynchronous=False,
            )
            print(f"Deposit of ${amount:.2f} made")
```

## Next

[Chapter 18: Monitoring Subscription Health →](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/18-monitoring-health/index.md)
