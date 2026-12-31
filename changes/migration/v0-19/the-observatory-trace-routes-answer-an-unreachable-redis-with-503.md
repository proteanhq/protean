---
table: server
order: 360
---
**The Observatory trace routes answer an unreachable Redis with 503**

The Observatory trace routes return 503 when a Redis call raises a `ConnectionError`, where 0.18 returned 500.
A `TimeoutError` still gives 500.
`GET /stream` sends one `error` event and ends the body.

---fix---

Check for 503 in a client or health check that read a 500 from a trace route as "Redis is down".
See [`GET /api/traces`](../../reference/server/observability.md#trace-history-get-apitraces) and [`GET /stream`](../../reference/server/observability.md#sse-stream-get-stream).
