# Chapter 4: Business Rules That Never Break

Chapter 2's `withdraw()` rejects a $200 withdrawal from an account with
$100, because it checks the balance before it raises the event. That check
lives in one method. The next method that lowers the balance, such as a fee
or an account closure, has to repeat it, and a method that leaves it out lets
the account go negative.

Now we add **invariants**, rules that are checked *after* every state mutation,
so the aggregate stays valid whichever method changed it.

## The Problem with Method-Level Validation

In Chapter 2, our `withdraw()` method checked `if amount > self.balance`
before it called `raise_()`. The check protects `withdraw()` only. Every
other method that changes the balance needs its own copy of the check.

Invariants check the aggregate's state **after** the `@apply` handler has
changed it, whichever method raised the event. In this chapter,
`withdraw()` drops its balance check, and an invariant takes its place.

## Post-Invariants

Add two invariants to the `Account` aggregate:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch04/domain.py:invariants"
```

Here is how they work:

1. When `raise_()` is called on an event-sourced aggregate, Protean:
    - Records the event
    - Calls the matching `@apply` handler (state is mutated)
    - Runs all `@invariant.post` methods
    - If any invariant raises `ValidationError`, the event is rejected:
      it is not recorded, the version does not move, and the field changes
      the handler made are undone

2. **`balance_must_not_be_negative`** ensures no operation can leave
   the account with a negative balance. We no longer need the manual check in
   `withdraw()`, because the invariant now handles it.

3. **`closed_account_must_have_zero_balance`** ensures an account
   cannot be closed while funds remain. This rule would be difficult to
   enforce with method-level checks alone because it spans two fields
   (`status` and `balance`).

## Closing an Account

We also add an `AccountClosed` event and a `close()` method:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch04/domain.py:account_closed_event"
```

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch04/domain.py:close_method"
```

And the corresponding `@apply` handler:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch04/domain.py:apply_account_closed"
```

## Invariants in Action

Let's exercise both invariants:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch04/domain.py:usage"
```

Run it:

```shell
$ python fidelis.py
Account opened: fb1e571b-165e-43de-bec8-c1fb5d9961eb
Overdraft rejected: {'balance': ['Insufficient funds: balance cannot be negative']}
Close rejected: {'status': ['Cannot close account with non-zero balance']}

Account status: CLOSED
Balance: $0.00

All checks passed!
```

Protean also logs each rejected command to standard error, as a warning and
an error with a traceback. The block above shows only what the script prints.

The overdraft attempt was caught by `balance_must_not_be_negative`, the `@apply` handler reduced the balance to
-$100, the invariant detected the violation, and Protean rejected the event.

The close attempt was caught by `closed_account_must_have_zero_balance`:
The `@apply` handler set `status = "CLOSED"`, but the invariant
saw the balance was still $100 and rejected the transition.

## Why Invariants Are Better

Invariants have important advantages over method-level checks:

| Method-Level Checks | Invariants |
|---------------------|-----------|
| Run before the event | Run after the `@apply` handler |
| Check preconditions | Validate postconditions |
| Can be bypassed by new code paths | Always enforced, every time |
| Must be duplicated across methods | Defined once, applied everywhere |

Neither kind of check runs between two events of a replay. When Protean rebuilds
an aggregate from its stored events, it runs the `@apply` handlers. After the
last event, it runs every post-invariant once on the rebuilt state.

!!! tip "Always Valid"
    Post-invariants guarantee that the aggregate is in a valid state
    after every single event. This is the "always valid" principle. There is no
    window where the aggregate exists in an invalid state.

## What We Built

- **Post-invariants** with `@invariant.post` that validate state after
  every `@apply` handler.
- **`balance_must_not_be_negative`**: Prevents overdrafts at the
  aggregate level.
- **`closed_account_must_have_zero_balance`**: Enforces a
  multi-field business rule.
- An **AccountClosed** event and `close()` method.
- Confidence that business rules are **always enforced**, regardless
  of how the aggregate is modified.

Next, we will write proper automated tests using Protean's fluent
testing DSL.

## Full Source

??? example "fidelis.py after chapter 4"

    ```python
    --8<-- "guides/getting-started/es-tutorial/ch04/domain.py:full"
    ```

## Next

[Chapter 5: Testing the Ledger →](05-testing-the-ledger.md)
