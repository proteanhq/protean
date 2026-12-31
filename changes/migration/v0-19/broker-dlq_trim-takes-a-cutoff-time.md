---
table: server
order: 290
---
**Broker `dlq_trim()` takes a cutoff time**

`dlq_trim()` raises `TypeError` for a Redis stream ID and `ValueError` for a naive `datetime`.

---fix---

Pass `older_than` as a timezone-aware `datetime`, such as `datetime(2026, 1, 1, tzinfo=UTC)`.
See the [`dlq_trim` reference](../../reference/adapters/broker/index.md#dead-letter-queues).
