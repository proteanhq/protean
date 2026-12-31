---
table: server
order: 280
---
**Broker `dlq_inspect()` is now `dlq_get()`**

A call to `dlq_inspect()` on the `Broker` service raises `AttributeError`.
The Observatory's OpenAPI operation ID for `GET /api/dlq/{dlq_id}` is now `dlq_get_api_dlq__dlq_id__get`.

---fix---

Rename the call, and the method on a custom broker, to [`dlq_get()`](../../reference/adapters/broker/index.md#dead-letter-queues).
The arguments do not change.
Regenerate an API client built from the Observatory's OpenAPI document.
