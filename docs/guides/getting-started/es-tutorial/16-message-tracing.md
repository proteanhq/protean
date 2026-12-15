# Chapter 16: Following the Trail with Message Tracing

An auditor asks: "Show me every system action triggered by deposit DEP-9921."
This deposit was over $10,000. It triggered a compliance alert. The alert
generated an investigation. The investigation led to an account hold.

To answer this, we need to trace the complete **causal chain** from the
original command through every downstream event and reaction.

## Correlation and Causation IDs

Every message in Protean carries two tracing identifiers:

- **Correlation ID**: Shared by all messages in a causal chain. If
  you set it on the initial command, every event raised by that command,
  every command issued by event handlers reacting to those events, and
  so on, all share the same correlation ID.
- **Causation ID**: Points to the message that directly caused this
  one, creating a parent-child relationship.

```
correlation_id: "audit-trail-dep-9921" (same for all)

MakeDeposit (causation_id: null)
  └── DepositMade (causation_id: MakeDeposit.id)
        ├── AccountSummary updated (causation_id: DepositMade.id)
        └── ComplianceAlert created (causation_id: DepositMade.id)
              └── AccountHoldPlaced (causation_id: ComplianceAlert.id)
```

## Setting the Correlation ID

Set it explicitly when processing a command:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch16/domain.py:correlated_deposit"
```

If you do not set a correlation ID, Protean generates one automatically.

## Tracing with the CLI

The `protean events trace` command visualizes the causal tree:

```shell
$ protean events trace audit-trail-dep-9921 --domain=fidelis
CMD MakeDeposit (...) @ 2025-06-15 10:30:00
├── EVT DepositMade (...) @ 2025-06-15 10:30:00
│   ├── EVT AccountFactEvent (...) @ 2025-06-15 10:30:00
│   └── CMD CreateComplianceAlert (...) @ 2025-06-15 10:30:01
│       └── EVT ComplianceAlertCreated (...) @ 2025-06-15 10:30:01
│           └── CMD PlaceAccountHold (...) @ 2025-06-15 10:30:02
│               └── EVT AccountHoldPlaced (...) @ 2025-06-15 10:30:02

Causation tree: 7 message(s) for correlation 'audit-trail-dep-9921'
```

For a flat, chronological view:

```shell
$ protean events trace audit-trail-dep-9921 --flat --domain=fidelis
```

## Tracing Events with Metadata

Add `--trace` to event CLI commands to see correlation and causation
IDs:

```shell
$ protean events read "fidelis::account-acc-7742" --trace --domain=fidelis
 Pos  Type          Time                 Correlation ID     Causation ID
 15   DepositMade   2025-06-15 10:30     audit-trail-d...   fidelis::ac...
 ...
```

```shell
$ protean events search --type=DepositMade --trace --domain=fidelis
```

## Programmatic Tracing

Use the causation chain API for programmatic access:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch16/domain.py:programmatic_tracing"
```

The `CausationNode` tree structure contains:

- `message_id`: The message's unique identifier
- `message_type`: The event or command type string
- `kind`: `"EVENT"` or `"COMMAND"`
- `stream`: The stream the message was written to
- `time`: When it was written, from `isoformat()`
- `global_position`: Its position across the whole event store
- `children`: List of `CausationNode` children

## Automatic Propagation

Correlation IDs propagate automatically through the system:

1. You set `correlation_id` on `domain.process()`
2. The command handler runs. Events raised by the aggregate inherit the
   correlation ID
3. Event handlers receive events with the correlation ID
4. When a handler issues a new command via `domain.process()`, the
   correlation ID is forwarded automatically
5. The chain continues through the entire causal flow

You never need to manually pass correlation IDs between handlers.

## What We Built

- **Correlation IDs** that link every message in a causal chain.
- **Causation IDs** that establish parent-child relationships.
- **`protean events trace`** CLI for tree and flat visualization.
- **`--trace`** flag on event CLI commands.
- **Programmatic API** with `trace_causation()`, `trace_effects()`,
  and `build_causation_tree()`.
- **Automatic propagation** through handlers and commands.

Message tracing is essential for debugging, auditing, and understanding the
behavior of event-driven systems. Next, we face a production incident, a
handler bug that fills the dead-letter queue.

## Full Source

??? example "ch16.py, 266 lines"

    ```python
    --8<-- "guides/getting-started/es-tutorial/ch16/domain.py:full"
    ```

## Next

[Chapter 17: Handling Failures with Dead Letter Queues →](17-dead-letter-queues.md)
