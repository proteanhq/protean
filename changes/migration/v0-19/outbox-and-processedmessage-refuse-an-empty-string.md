---
table: fields
order: 320
---
**`Outbox` and `ProcessedMessage` refuse an empty string**

Building an `Outbox` with `id`, `message_id`, `stream_name`, `type`, `status` or `target_broker` set to `""`, or a `ProcessedMessage` with `id`, `message_id` or `handler` set to `""`, raises `ValidationError`.

---fix---

Pass the value.
Where `[outbox] broker` is `""` or `external_brokers` holds `""`, name a configured broker.
Protean fills the other fields of the rows it writes.
