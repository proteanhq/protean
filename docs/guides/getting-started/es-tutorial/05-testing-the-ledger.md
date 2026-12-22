# Chapter 5: Testing the Ledger

We have been running code manually in scripts and the Protean shell. It is time
for proper automated tests. Now we discover Protean's testing DSL, a fluent API
that reads like English: "given an Account after these events, process this
command."

## The Testing DSL

This chapter's tests use pytest. Install it:

```shell
pip install pytest
```

The tests live in `fidelis.py`, below the domain elements. Protean's
`given()` function starts a test sentence. The top of `fidelis.py` imports
it, with `pytest` and `DomainFixture`:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch05/domain.py:imports"
```

The DSL chains three concepts:

1. **`given(Aggregate, ...events)`**: Set up aggregate history
2. **`.process(Command)`**: Dispatch a command through the full pipeline
3. **Assert** the result, `.accepted`, `.rejected`, `.events`, etc.

## Setting Up Tests

Add two fixtures to `fidelis.py`. The first sets up the domain once with
`DomainFixture`, and the second opens a domain context for each test:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch05/domain.py:conftest"
```

Then add reusable event fixtures to `fidelis.py`:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch05/domain.py:fixtures"
```

## Testing Account Creation

Add each test in this chapter to `fidelis.py`. When no prior events exist,
use `given(Account)` with no event arguments:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch05/domain.py:test_create"
```

Key assertions:

- **`result.accepted`**: The command was processed successfully.
- **`AccountOpened in result.events`**: The `EventLog` supports `in`
  for type checking.
- **`result.events[AccountOpened]`**: Access the event instance by
  type.
- **`result.holder_name`**: The result proxies attribute access to the
  aggregate, so you can check final state directly.

## Testing with History

When an account already exists, seed the event store with prior events:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch05/domain.py:test_deposit"
```

`given(Account, account_opened)` tells the DSL: "create an Account by
replaying this event, then process the command." The command handler
loads the aggregate (which now has a $1,000 balance from the
`AccountOpened` event), calls `deposit()`, and persists.

## Testing Rejections

When a command violates a business rule, use `.rejected`:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch05/domain.py:test_rejection"
```

- **`result.rejected`**: The command was rejected (a `ValidationError`
  was raised).
- **`result.rejection_messages`**: A flat list of error strings from
  the `ValidationError`.
- **`len(result.events) == 0`**: No events were recorded because the
  command was rejected.

## Multi-Command Chaining

Test an entire lifecycle by chaining `.process()` calls:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch05/domain.py:test_lifecycle"
```

Each `.process()` builds on the state left by the previous one.
`.events` always reflects the **last** command, while `.all_events`
accumulates events across **all** chained commands.

## Testing Invariant Violations

Verify that the "cannot close with balance" invariant works:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch05/domain.py:test_close_rejection"
```

## Running the Tests

```shell
$ pytest fidelis.py -v
fidelis.py::test_open_account PASSED
fidelis.py::test_deposit_increases_balance PASSED
fidelis.py::test_overdraft_is_rejected PASSED
fidelis.py::test_full_account_lifecycle PASSED
fidelis.py::test_cannot_close_with_balance PASSED

5 passed in 0.37s
```

## Why Integration Tests?

`given().process()` runs the **full pipeline** by calling `domain.process()`.
`domain.process()` routes to the command handler, and the handler loads the
aggregate from the event store, calls the domain method, persists the result,
and returns. There are no mocks.

This is deliberate. Event-sourced systems derive their state from events.
Mocking the event store would defeat the purpose. The testing DSL makes
integration tests fast enough (in-memory) and expressive enough (fluent API)
that you rarely need unit tests with mocks.

## What We Built

- **`given(Account)`** for testing creation commands.
- **`given(Account, event1, event2)`** for testing with prior history.
- **`.process(Command)`** to dispatch through the full pipeline.
- **`.accepted`** and **`.rejected`** for asserting outcomes.
- **`EventLog`** with `in`, `[]`, `.types`, `.first`, `.last`.
- **Multi-command chaining** with `.process().process()`.
- **`.all_events`** for cross-command event accumulation.
- **`.rejection_messages`** for flat error string access.

That completes Part I. We have a banking ledger with business rules
and comprehensive tests. In Part II, we will grow the platform with
projections, event handlers, async processing, and cross-aggregate
coordination.

## Full Source

??? example "fidelis.py after chapter 5"

    ```python
    --8<-- "guides/getting-started/es-tutorial/ch05/domain.py:full"
    ```

## Next

[Chapter 6: The Account Dashboard →](06-account-dashboard.md)
