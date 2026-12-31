---
table: server
order: 300
---
**The inline broker keeps its DLQ on `{stream}:dlq`**

On the inline broker, `get_dlq_messages()`, `reprocess_dlq_message()` and `_dead_letter_queue` are gone.
`dlq_depth()` counts entries, so a DLQ alert threshold can fire.

---fix---

Call `dlq_list()` and `dlq_replay()` on the `Broker` service.
Read the original message ID from `original_id`, because `dlq_id` is the entry's own ID.
See [Dead-letter queues](../../reference/adapters/broker/index.md#dead-letter-queues).
