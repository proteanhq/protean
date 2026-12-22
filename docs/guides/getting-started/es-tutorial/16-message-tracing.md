# Chapter 16: Following the Trail with Message Tracing

An auditor asks: "Show me every message that deposit DEP-9921 produced."
The deposit was over $10,000, so the compliance handler printed an alert for it.

To answer, we trace the **causal chain** from the original command through
every message that followed from it.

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
  └── DepositMade (causation_id: the MakeDeposit message ID)
```

If a handler reacting to `DepositMade` issued a command, that command would
join the chain with `DepositMade` as its cause. The `ComplianceAlertHandler`
in this chapter prints an alert and writes no message, so the chain ends at
`DepositMade`.

## Setting the Correlation ID

Set it explicitly when processing a command:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch16/domain.py:correlated_deposit"
```

If you do not set a correlation ID, Protean generates one automatically.

## Tracing with the CLI

Save the Full Source below as `fidelis.py` and run it. It opens an account
and makes the DEP-9921 deposit with the correlation ID `audit-trail-dep-9921`:

```shell
$ python fidelis.py
Account opened: d253f45c-e86f-44f8-a658-32a0e49779a9
  [COMPLIANCE] Large deposit alert: $15000.00 into account d253f45c-e86f-44f8-a658-32a0e49779a9
Deposit of $15,000.00 made

=== Causation Tree ===
Root: Fidelis.MakeDeposit.v1 (COMMAND)
  Stream: fidelis::account:command-ca824de2-f790-43ee-9a3f-343f99094e54
  -> Fidelis.DepositMade.v1 (EVENT)
     Stream: fidelis::account-d253f45c-e86f-44f8-a658-32a0e49779a9

Chain to root: ['Fidelis.MakeDeposit.v1']
Effects: ['Fidelis.DepositMade.v1']

Final balance: $20000.00

All checks passed!
```

The `protean events trace` command prints the causal tree:

```shell
$ protean events trace audit-trail-dep-9921 --domain=fidelis
CMD Fidelis.MakeDeposit.v1 (28ea4998-7612-4e0e-be08-ded205c2c3a7) @ 2026-12-22 03:44:36
└── EVT Fidelis.DepositMade.v1 (fidelis::account-d253f45c-e86f-44f8-a658...) @ 2026-12-22 03:44:36

Causation tree: 2 message(s) for correlation ID 'audit-trail-dep-9921'
```

For a flat, chronological view:

```shell
$ protean events trace audit-trail-dep-9921 --flat --domain=fidelis
┏━━━━━━━━━━┳━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Position ┃ Global Pos ┃ Type                   ┃ Stream                   ┃ Time                ┃ Correlation ID ┃ Causation ID             ┃ Data Keys                ┃
┡━━━━━━━━━━╇━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│        0 │          3 │ Fidelis.MakeDeposit.v1 │ fidelis::account:comman… │ 2026-12-22 03:44:36 │ audit-tr...    │                          │ amount, reference,       │
│          │            │                        │                          │                     │                │                          │ account_id               │
│        1 │          4 │ Fidelis.DepositMade.v1 │ fidelis::account-d253f4… │ 2026-12-22 03:44:36 │ audit-tr...    │ 28ea4998-7612-4e0e-be08… │ amount, reference,       │
│          │            │                        │                          │                     │                │                          │ account_id               │
└──────────┴────────────┴────────────────────────┴──────────────────────────┴─────────────────────┴────────────────┴──────────────────────────┴──────────────────────────┘

Found 2 event(s) for correlation ID 'audit-trail-dep-9921'
```

## Tracing Events with Metadata

Add `--trace` to event CLI commands to see correlation and causation
IDs. Use the account ID your run printed:

```shell
$ protean events read "fidelis::account-d253f45c-e86f-44f8-a658-32a0e49779a9" --trace --domain=fidelis
┏━━━━━━━━━━┳━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Position ┃ Global Pos ┃ Type                     ┃ Time                ┃ Correlation ID ┃ Causation ID                         ┃ Data Keys                             ┃
┡━━━━━━━━━━╇━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│        0 │          2 │ Fidelis.AccountOpened.v1 │ 2026-12-22 03:44:36 │ 8ceeaf60...    │ f0235fcb-982d-47a1-98fd-dcf768a7e167 │ account_id, holder_name,              │
│          │            │                          │                     │                │                                      │ account_number, opening_deposit       │
│        1 │          4 │ Fidelis.DepositMade.v1   │ 2026-12-22 03:44:36 │ audit-tr...    │ 28ea4998-7612-4e0e-be08-ded205c2c3a7 │ amount, reference, account_id         │
└──────────┴────────────┴──────────────────────────┴─────────────────────┴────────────────┴──────────────────────────────────────┴───────────────────────────────────────┘

Showing 2 event(s) from position 0
```

The account opening has a correlation ID that Protean generated, because the
`OpenAccount` command did not set one.

```shell
$ protean events search --type=DepositMade --trace --domain=fidelis
┏━━━━━━━━━━┳━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Position ┃ Global Pos ┃ Type                   ┃ Stream                   ┃ Time                ┃ Correlation ID ┃ Causation ID             ┃ Data Keys                ┃
┡━━━━━━━━━━╇━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│        1 │          4 │ Fidelis.DepositMade.v1 │ fidelis::account-d253f4… │ 2026-12-22 03:44:36 │ audit-tr...    │ 28ea4998-7612-4e0e-be08… │ amount, reference,       │
│          │            │                        │                          │                     │                │                          │ account_id               │
└──────────┴────────────┴────────────────────────┴──────────────────────────┴─────────────────────┴────────────────┴──────────────────────────┴──────────────────────────┘

Found 1 event(s) matching type 'DepositMade'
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

??? example "fidelis.py after chapter 16"

    ```python
    --8<-- "guides/getting-started/es-tutorial/ch16/domain.py:full"
    ```

## Next

[Chapter 17: Handling Failures with Dead Letter Queues →](17-dead-letter-queues.md)
