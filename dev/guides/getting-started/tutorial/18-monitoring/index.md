# Chapter 18: Monitoring Subscription Health

After the DLQ incident in Chapter 17, the team realizes they need to know about problems *before* customers call support. We need proactive monitoring of the message processing pipeline.

## Checking Subscription Status

The quickest way to check health is the CLI. Run it while the bug from Chapter 17 still has a message in the DLQ:

```
$ protean subscriptions status --domain bookshelf
                                            Subscriptions: bookshelf
┏━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━┳━━━━━━━━━┳━━━━━━━━━┳━━━━━┳━━━━━━━━━━━┳━━━━━━━━┓
┃ Handler              ┃ Type   ┃ Stream                   ┃ Lag ┃ Lag (s) ┃ Pending ┃ DLQ ┃ Consumers ┃ Status ┃
┡━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━╇━━━━━━━━━╇━━━━━━━━━╇━━━━━╇━━━━━━━━━━━╇━━━━━━━━┩
│ BookEventHandler     │ stream │ bookshelf::book          │   0 │       - │       0 │   1 │         2 │ ok     │
│ OrderEventHandler    │ stream │ bookshelf::order         │   0 │       - │       0 │   - │         2 │ ok     │
│ BookReportHandler    │ stream │ bookshelf::book          │   0 │       - │       0 │   1 │         1 │ ok     │
│ BookCommandHandler   │ stream │ bookshelf::book:command  │   0 │       - │       0 │   - │         2 │ ok     │
│ OrderCommandHandler  │ stream │ bookshelf::order:command │   0 │       - │       0 │   - │         2 │ ok     │
│ BookCatalogProjector │ stream │ bookshelf::book          │   0 │       - │       0 │   1 │         2 │ ok     │
│ OutboxProcessor      │ outbox │ default → default        │   0 │       - │       0 │   - │         - │ ok     │
└──────────────────────┴────────┴──────────────────────────┴─────┴─────────┴─────────┴─────┴───────────┴────────┘

7 subscription(s), 7 ok
```

Key metrics:

- **Lag**: Messages in the stream that the handler's consumer group has not read yet. High lag means the handler is falling behind. For the `OutboxProcessor` row, Lag counts outbox rows not yet published.
- **Lag (s)**: Filled for event-store subscriptions only: `0` when caught up, otherwise the seconds since the last position the subscription processed. Stream subscriptions show `-`.
- **Pending**: Messages delivered to a consumer and not yet acknowledged. A message stays pending while its handler runs, and also when a consumer stops before it acknowledges.
- **DLQ**: Messages in the stream's dead-letter queue. The count is per stream, so every handler on `bookshelf::book` shows the one failed message.
- **Consumers**: Consumers in the handler's consumer group. Redis keeps a consumer from an earlier server run in the group, so the count grows when the server restarts.
- **Status**: `ok`, `lagging` or `unknown`.

## The Observatory Dashboard

For real-time monitoring, use the Observatory:

```
$ protean observatory --domain bookshelf --port 9000
2026-12-22T03:44:31.174878Z [info     ] Starting Protean Observatory on 127.0.0.1:9000 [protean.server.observatory] causation_id= correlation_id=
INFO:     Started server process [45676]
INFO:     Waiting for application startup.
INFO:     Application startup complete.
INFO:     Uvicorn running on http://127.0.0.1:9000 (Press CTRL+C to quit)
```

The Observatory has no authentication, and it binds to `127.0.0.1` by default, so only your own machine can reach it.

Open `http://localhost:9000` in your browser to see:

- **Subscription status**: Lag, pending, and DLQ counts for every handler.
- **Processing rates**: Messages processed per second.
- **Error rates**: Recent failures and their handlers.
- **Live trace stream**: Server-sent events showing message processing in real time.

To watch several domains from one Observatory, pass `--domain` once for each domain.

## Metrics Endpoint

The Observatory exposes a `/metrics` endpoint in Prometheus format:

```
$ curl http://localhost:9000/metrics
# HELP protean_subscription_consumer_lag Messages behind stream head
# TYPE protean_subscription_consumer_lag gauge
...
protean_subscription_consumer_lag{domain="bookshelf",handler="BookEventHandler",stream="bookshelf::book",type="stream"} 0
...
protean_subscription_consumer_lag{domain="bookshelf",handler="OrderEventHandler",stream="bookshelf::order",type="stream"} 0
...
```

The [metrics reference](https://docs.proteanhq.com/dev/reference/server/observability/#prometheus-metrics-get-metrics) lists every metric. Connect the endpoint to Prometheus and Grafana for production dashboards and alerting.

## Setting Up Alerts

A basic Prometheus alert for subscription lag:

```
groups:
  - name: bookshelf
    rules:
      - alert: HighSubscriptionLag
        expr: protean_subscription_consumer_lag > 100
        for: 5m
        labels:
          severity: warning
        annotations:
          summary: "Handler {{ $labels.handler }} has high lag"
```

## What We Built

- **`protean subscriptions status`** for quick health checks.
- The **Observatory dashboard** for real-time monitoring.
- A **Prometheus metrics endpoint** for production alerting.
- Understanding of key metrics: lag, pending, DLQ depth.

In the next chapter, we will tackle a bulk import scenario that requires priority lanes to avoid starving production traffic.

## Next

[Chapter 19: The Great Catalog Import, Run on Priority Lanes →](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/19-priority-lanes/index.md)
