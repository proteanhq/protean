---
table: server
order: 350
---
**The Observatory DLQ endpoints reach a subscriber's named broker**

`/api/dlq` lists, replays and purges the entries on the broker that a subscriber's `broker=` option names, where 0.18 used the `default` broker only.
`total_count` can rise.
With `?subscription=`, it can fall.
The inspect, replay, replay-all and purge endpoints return 500 when a named broker they read fails.
When no DLQ stream of the requested subscription is on a broker with dead letter queue support, `GET /api/dlq` returns 501, and replay-all and purge return 503, where 0.18 returned 200 if `default` had support.
When only `default` lacks support, a request that covers a stream on a broker with support is served, where 0.18 returned 501 or 503.

---fix---

Before you run a script that calls replay-all or purge for a subscriber on another broker, list the entries with `GET /api/dlq?subscription=<stream>&limit=200`.
When `total_count` is above 200, read the next pages with `offset`.
In a client that reads 501 or 503 as "no DLQ support", expect the status that the [`GET /api/dlq` reference](../../reference/server/observability.md#dlq-messages-get-apidlq) gives for each case.
