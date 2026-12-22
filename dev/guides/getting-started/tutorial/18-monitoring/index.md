# Chapter 18: Monitoring Subscription Health

After the DLQ incident in Chapter 17, the team realizes they need to know about problems *before* customers call support. We need proactive monitoring of the message processing pipeline.

## Checking Subscription Status

The quickest way to check health is the CLI:

```
$ protean subscriptions status --domain bookshelf
Subscription                  Stream                    Lag    Pending  DLQ
BookCommandHandler            bookshelf::book:command   0      0        0
OrderCommandHandler           bookshelf::order:command  0      0        0
BookEventHandler              bookshelf::book           0      0        0
OrderEventHandler             bookshelf::order          2      1        0
BookCatalogProjector          bookshelf::book           0      0        0
BookReportHandler             bookshelf::book-fact      0      0        3
```

Key metrics:

- **Lag**: Messages waiting to be processed. High lag means the handler is falling behind.
- **Pending**: Messages currently being processed (acknowledged but not yet completed).
- **DLQ**: Messages that failed all retries.

## The Observatory Dashboard

For real-time monitoring, use the Observatory:

```
$ protean observatory --domain bookshelf --host 0.0.0.0 --port 9000
Observatory running at http://0.0.0.0:9000
Monitoring domains: bookshelf
```

Open `http://localhost:9000` in your browser to see:

- **Subscription status**: Lag, pending, and DLQ counts for every handler.
- **Processing rates**: Messages processed per second.
- **Error rates**: Recent failures and their handlers.
- **Live trace stream**: Server-sent events showing message processing in real time.

The Observatory can monitor multiple domains simultaneously:

```
$ protean observatory \
  --domain bookshelf \
  --domain inventory_service \
  --host 0.0.0.0 --port 9000
```

## Metrics Endpoint

The Observatory exposes a `/metrics` endpoint in Prometheus format:

```
$ curl http://localhost:9000/metrics
# HELP protean_subscription_consumer_lag Messages behind stream head
# TYPE protean_subscription_consumer_lag gauge
protean_subscription_consumer_lag{domain="bookshelf",handler="BookEventHandler",stream="bookshelf::book",type="stream"} 0
protean_subscription_consumer_lag{domain="bookshelf",handler="OrderEventHandler",stream="bookshelf::order",type="stream"} 2
...
```

Connect this to Prometheus and Grafana for production dashboards and alerting.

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
