---
table: server
order: 340
---
**DLQ depth counts subscriber and backfill DLQs**

`protean subscriptions status`, `/readyz`, the Observatory and the `protean_subscription_dlq_depth` metric report higher counts, so an alert on a depth above 0 can start to fire.
In 0.18 a subscriber's `dlq_depth` was always `0`.

---fix---

List the entries with [`protean dlq list`](../../reference/cli/data/dlq.md).
Clear them with `protean dlq replay` or `protean dlq purge`.
[How it works](../../reference/cli/runtime/subscriptions.md#how-it-works) names the DLQ streams that `dlq_depth` counts for each subscription type.
