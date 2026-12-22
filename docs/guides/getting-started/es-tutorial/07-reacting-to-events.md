# Chapter 7: Reacting to Events

The compliance team mandates that every deposit over $10,000 triggers a
suspicious-activity alert. The marketing team wants a welcome email when
a new account opens. These are **side effects** that do not belong in
the aggregate or the projector. Now we create **event handlers**, decoupled
listeners that react to events and trigger external actions.

## Event Handlers vs. Projectors

| | Projectors | Event Handlers |
|---|-----------|---------------|
| **Purpose** | Maintain read models | Trigger side effects |
| **State** | Update projections | Stateless |
| **Decorator** | `@on(EventType)` | `@handle(EventType)` |
| **Output** | Projection writes | Commands, API calls, logs |

Both consume events, but their responsibilities are different.

## The Compliance Alert Handler

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch07/domain.py:compliance_handler"
```

This handler watches all `DepositMade` events. When one exceeds $10,000,
it prints an alert. In a real system, this would create a
`ComplianceAlert` aggregate or call an external service.

## The Notification Handler

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch07/domain.py:notification_handler"
```

A single event handler can handle multiple event types. The
`NotificationHandler` listens for both `AccountOpened` (welcome message)
and `WithdrawalMade` (large withdrawal alert).

## Multiple Consumers, One Event

A key principle of event-driven architecture: **a single event can be
consumed by multiple listeners**. When a large deposit occurs:

1. The **AccountSummaryProjector** updates the dashboard
2. The **ComplianceAlertHandler** triggers an alert
3. The **NotificationHandler** could send a receipt

None of these consumers know about each other. They are decoupled by
the event.

## Trying It Out

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch07/domain.py:usage"
```

```shell
$ python fidelis.py
=== Opening Account ===
  [NOTIFICATION] Welcome, Alice Johnson! Your account ACC-001 is now active.

=== Large Deposit ===
  [COMPLIANCE] Large deposit alert: $15000.00 into account e748831b-ff18-4517-a247-3b2a8e4cc1f5

=== Large Withdrawal ===
  [NOTIFICATION] Large withdrawal alert: $6000.00 from account e748831b-ff18-4517-a247-3b2a8e4cc1f5

Final balance: $9500.00

All checks passed!
```

## Issuing Commands from Handlers

A handler can also send a command with `current_domain.process()` to start
work in another aggregate. The handler connects the two aggregates, and the
aggregate that raised the event knows nothing about the other one. In
[Chapter 9](09-transferring-funds.md), a process manager uses this to move
money between accounts.

## What We Built

- **ComplianceAlertHandler**: Reacts to large deposits.
- **NotificationHandler**: Sends welcome messages and withdrawal alerts.
- Event handlers that are **stateless** and **decoupled** from the
  aggregate.

Our system now reacts to events. But everything still runs synchronously, a
slow compliance check blocks the deposit response. In the next chapter, we will
switch to asynchronous processing with Redis and the Protean server.

## Full Source

??? example "fidelis.py after chapter 7"

    ```python
    --8<-- "guides/getting-started/es-tutorial/ch07/domain.py:full"
    ```

## Next

[Chapter 8: Going Async with the Server →](08-going-async.md)
