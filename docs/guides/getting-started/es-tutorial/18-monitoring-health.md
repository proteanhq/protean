# Chapter 18: Monitoring Subscription Health

After the DLQ incident, the team realizes they need **proactive monitoring**.
They should know when a handler is falling behind or accumulating failures, not
discover it from a customer complaint.

## Checking Subscription Status

Save the Full Source below as `fidelis.py` and run it. It opens an account and
makes two deposits:

```shell
$ python fidelis.py
Account opened: b5f28d9d-ec59-4c2c-8edb-ac0b27c953a0
Deposit of $500.00 made
Deposit of $12000.00 made
```

The `protean subscriptions status` command gives a dashboard of all
subscriptions:

```shell
$ protean subscriptions status --domain=fidelis
                                               Subscriptions: fidelis
┏━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━┳━━━━━━━━━┳━━━━━━━━━┳━━━━━┳━━━━━━━━━━━┳━━━━━━━━━┓
┃ Handler                 ┃ Type   ┃ Stream                   ┃ Lag ┃ Lag (s) ┃ Pending ┃ DLQ ┃ Consumers ┃ Status  ┃
┡━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━╇━━━━━━━━━╇━━━━━━━━━╇━━━━━╇━━━━━━━━━━━╇━━━━━━━━━┩
│ ComplianceAlertHandler  │ stream │ fidelis::account         │   - │       - │       0 │   - │         - │ unknown │
│ AccountCommandHandler   │ stream │ fidelis::account:command │   - │       - │       0 │   - │         - │ unknown │
│ AccountSummaryProjector │ stream │ fidelis::account         │   - │       - │       0 │   - │         - │ unknown │
│ OutboxProcessor         │ outbox │ default → default        │   0 │       - │       0 │   - │         - │ ok      │
└─────────────────────────┴────────┴──────────────────────────┴─────┴─────────┴─────────┴─────┴───────────┴─────────┘

4 subscription(s), 1 ok, 3 unknown
```

On a fresh Redis, the stream subscriptions show `unknown` because the server
has not started yet, so their consumer groups do not exist. Start the server with
`protean server --domain=fidelis`, let it process the messages, and check
again:

```shell
$ protean subscriptions status --domain=fidelis
                                               Subscriptions: fidelis
┏━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━┳━━━━━━━━━┳━━━━━━━━━┳━━━━━┳━━━━━━━━━━━┳━━━━━━━━┓
┃ Handler                 ┃ Type   ┃ Stream                   ┃ Lag ┃ Lag (s) ┃ Pending ┃ DLQ ┃ Consumers ┃ Status ┃
┡━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━╇━━━━━━━━━╇━━━━━━━━━╇━━━━━╇━━━━━━━━━━━╇━━━━━━━━┩
│ ComplianceAlertHandler  │ stream │ fidelis::account         │   0 │       - │       0 │   - │         1 │ ok     │
│ AccountCommandHandler   │ stream │ fidelis::account:command │   0 │       - │       0 │   - │         1 │ ok     │
│ AccountSummaryProjector │ stream │ fidelis::account         │   0 │       - │       0 │   - │         1 │ ok     │
│ OutboxProcessor         │ outbox │ default → default        │   0 │       - │       0 │   - │         - │ ok     │
└─────────────────────────┴────────┴──────────────────────────┴─────┴─────────┴─────────┴─────┴───────────┴────────┘

4 subscription(s), 4 ok
```

Key metrics:

- **Lag**: How many messages the handler has not yet read. High
  lag means the handler is falling behind.
- **Lag (s)**: Seconds behind the stream head. Only event-store subscriptions
  report it, so stream subscriptions show `-`.
- **Pending**: Messages delivered to a consumer and not yet acknowledged.
- **DLQ**: Number of messages in the dead-letter queue.
- **Consumers**: Number of consumers in the handler's consumer group.
- **Status**: `ok` when lag and pending are both 0, `lagging` when either is
  above 0, and `unknown` when the lag cannot be read.

For machine-readable output:

```shell
$ protean subscriptions status --domain=fidelis --json
```

## The Observatory

For real-time monitoring, launch the **Observatory**, Protean's built-in
observability dashboard. It runs on FastAPI and Uvicorn, which come with the
`server` extra:

```shell
$ pip install "protean[shell,redis,message-db,server]"
$ protean observatory --domain=fidelis --port=9000
INFO:     Started server process [57175]
INFO:     Waiting for application startup.
INFO:     Application startup complete.
INFO:     Uvicorn running on http://127.0.0.1:9000 (Press CTRL+C to quit)
```

The Observatory provides:

- **Live message traces**: A real-time stream of `handler.started`,
  `handler.completed`, `handler.failed`, `message.acked`,
  `message.dlq` events via Server-Sent Events.
- **Subscription status**: The same data as the CLI, auto-refreshing
  every 5 seconds.
- **DLQ management**: Inspect, replay, and purge directly from the
  web interface.
- **Stream health**: Queue depths per stream.

### Observatory API Endpoints

| Endpoint | Description |
|----------|-------------|
| `GET /` | Dashboard |
| `GET /stream` | SSE real-time trace stream |
| `GET /api/health` | Health check |
| `GET /api/subscriptions` | Subscription status |
| `GET /api/traces` | Recent trace history |
| `GET /api/streams` | Stream information |
| `GET /api/outbox` | Outbox status |
| `GET /metrics` | Prometheus metrics |

## Prometheus Metrics

The Observatory exposes Prometheus-compatible metrics at `/metrics`. These are
the lines for the `ComplianceAlertHandler` after the server has processed the
deposits:

```
protean_subscription_consumer_lag{domain="fidelis",handler="ComplianceAlertHandler",stream="fidelis::account",type="stream"} 0
protean_subscription_pending_messages{domain="fidelis",handler="ComplianceAlertHandler",stream="fidelis::account",type="stream"} 0
protean_subscription_dlq_depth{domain="fidelis",handler="ComplianceAlertHandler",stream="fidelis::account",type="stream"} 0
protean_subscription_status{domain="fidelis",handler="ComplianceAlertHandler",stream="fidelis::account",type="stream"} 1
```

`protean_subscription_status` is 1 when the subscription is `ok` and 0
otherwise.

These metrics can be scraped by Grafana, Datadog, or any Prometheus-
compatible monitoring tool. Set alerts on:

- `protean_subscription_consumer_lag > 100`: Handler falling behind
- `protean_subscription_dlq_depth > 0`: Failed messages accumulating

## Trace Events

The engine emits a structured trace event at each stage of message
processing: when a handler starts, completes or fails, when a message is
acknowledged, returned for retry or moved to the DLQ, and when the outbox
publishes a message or fails to publish it. The
[Observability reference](../../../reference/server/observability.md#event-types)
lists every event type. The Observatory's live view and trace history read
these events.

## What We Built

- **`protean subscriptions status`** for quick health checks.
- The **Observatory** for real-time monitoring and DLQ management.
- **Prometheus metrics** for production alerting.
- Understanding of **trace events** emitted by the engine.

With monitoring in place, we can detect problems early. In the next chapter, a
bank acquisition triggers a large migration. We learn how to run that migration
without disrupting production.

## Full Source

??? example "fidelis.py after chapter 18"

    ```python
    --8<-- "guides/getting-started/es-tutorial/ch18/domain.py:full"
    ```

## Next

[Chapter 19: The Great Migration, Run on Priority Lanes →](19-priority-lanes.md)
