# Chapter 9: Transferring Funds

The product team wants account-to-account transfers. This is not a
single-aggregate operation. It involves debiting one account and crediting
another. If the debit succeeds but the credit fails, we have inconsistent
state.

Now we introduce a **process manager**, a stateful coordinator that
orchestrates multi-step workflows across aggregates using events and commands.

## Why Not a Single Transaction?

In DDD, each aggregate is a transaction boundary. You cannot modify
two aggregates in the same transaction. A funds transfer must:

1. Debit the source account
2. Credit the destination account
3. Return the debit to the source account if the destination declines the
   credit

A process manager coordinates these steps through events and commands,
maintaining eventual consistency.

## Accounts That Decline a Transfer

The process manager has to learn when a step fails. A `ValidationError`
cannot tell it. In synchronous processing, each command the process manager
sends joins the process manager's own Unit of Work, and a failed command
rolls back that whole Unit of Work (see
[Nested Units of Work](../../concepts/foundations/changing-state.md#nested-units-of-work)).

So the account records a refusal as an event. Each transfer command carries a
`transfer_id`, and the account raises `WithdrawalDeclined` when the balance
is too low, or `DepositDeclined` when the account is closed:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch09/domain.py:declines"
```

When the account refuses a deposit or withdrawal that has no `transfer_id`,
it still raises `ValidationError`. The full source below defines the
two new events and an `@apply` handler for each, which leaves the balance
unchanged. It also brings back `close()`, `CloseAccount` and the
`closed_account_must_have_zero_balance` invariant from
[Chapter 4](04-business-rules.md). The transfer handler loads the source and
the destination account first, so an ID that names no account raises
`ObjectNotFoundError`. `Transfer.initiate()` then rejects an amount that is
not positive. Both checks run before any account changes.

The `transfer_id` on the account events also tells the process manager
which transfer the event belongs to.

## The Transfer Aggregate

Next, we define a `Transfer` aggregate to represent the transfer
itself:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch09/domain.py:transfer_identity"
--8<-- "guides/getting-started/es-tutorial/ch09/domain.py:transfer_events"
```

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch09/domain.py:transfer_aggregate"
```

The transfer tracks its own lifecycle: INITIATED → COMPLETED or FAILED.

## The Process Manager

The `FundsTransferPM` process manager listens to events from both
the Transfer and Account streams and coordinates the flow:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch09/domain.py:process_manager"
```

Key concepts:

- **`@handle(TransferInitiated, start=True, correlate="transfer_id")`**:
  `start=True` means "create a new PM instance when this event
  arrives." The `correlate` parameter maps the event to the PM
  instance.
- **`correlate="transfer_id"`** on the account events routes them to
  the correct PM instance based on the transfer ID. An account event with
  no `transfer_id`, such as a deposit at the counter, matches no instance,
  and the PM skips it.
- Each handler can issue commands via `current_domain.process()` to
  trigger work in other aggregates.
- **`mark_as_complete()`** and **`end=True`** end the process. No further
  events will be processed for this instance.

## The Flow

```
InitiateTransfer (command)
    └── TransferInitiated (event)
            └── PM: on_transfer_initiated()
                    └── MakeWithdrawal (command to source account)
                            └── WithdrawalMade (event)
                                    └── PM: on_withdrawal_made()
                                            └── MakeDeposit (command to dest)
                                                    └── DepositMade (event)
                                                            └── PM: on_deposit_made()
                                                                    └── CompleteTransfer
                                                                            └── TransferCompleted
                                                                                    └── PM: on_transfer_completed()
```

If the source account has too little money:

```
MakeWithdrawal (command)
    └── WithdrawalDeclined (event)
            └── PM: on_withdrawal_declined()
                    └── FailTransfer (command)
                            └── TransferFailed (event)
                                    └── PM: on_transfer_failed()
```

If the destination account is closed, the PM returns the money:

```
MakeDeposit (command to dest)
    └── DepositDeclined (event)
            └── PM: on_deposit_declined()
                    └── FailTransfer (command)
                            └── TransferFailed (event)
                                    └── PM: on_transfer_failed()
                                            └── MakeDeposit (command to source)
```

`on_transfer_failed()` sends the returning deposit only when the PM's status
is `reversing`. Each handler changes one aggregate, so the failed transfer and
the returned deposit commit in separate Units of Work.

## Running It

When it runs as a script, chapter 9's `fidelis.py` sets `event_processing` and
`command_processing` to `sync`. Each `domain.process()` call then runs the
whole flow, process manager included, before it returns. The script needs no
server, and it can read the result at once.

Move chapter 8's `domain.toml` out of the folder first. Protean reads it from
the script's folder, and its event store setting needs Message DB running:

```shell
mv domain.toml domain.toml.ch08
```


```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch09/domain.py:usage"
```

```shell
$ python fidelis.py
Transfer of $3000.00: COMPLETED, Alice has $7000.00
Transfer of $500.00: FAILED, Alice has $7000.00
Transfer of $20000.00: FAILED, Alice has $7000.00

All checks passed!
```

## Process Manager State

Process managers are themselves event-sourced. Their state changes are
persisted as **transition events** in the event store. When the server
restarts, PM instances are reconstituted from their transition events,
just like aggregates.

## What We Built

- A **Transfer** aggregate with its own event stream.
- A **FundsTransferPM** process manager that coordinates the
  multi-step transfer workflow.
- **Cross-aggregate coordination** through events and commands.
- **`start=True`** and **`correlate=`** for PM lifecycle management.
- **`mark_as_complete()`** for process termination.
- **Decline events** that report a failed step to the PM.
- Failure handling that returns the withdrawn amount when the deposit is
  declined.

Process managers are the event-sourcing answer to distributed
transactions. They maintain eventual consistency without distributed
locks.

## Full Source

??? example "fidelis.py after chapter 9"

    ```python
    --8<-- "guides/getting-started/es-tutorial/ch09/domain.py:full"
    ```

## Next

[Chapter 10: Entities Inside Aggregates →](10-entities-inside-aggregates.md)
