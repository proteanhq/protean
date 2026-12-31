---
table: adapter-authors
order: 350
---
**Dead letter queue operations move to `DeadLetterQueuePort`**

A broker that declares `BrokerCapabilities.DEAD_LETTER_QUEUE` or `ENTERPRISE_STREAMING` and does not subclass `DeadLetterQueuePort` raises `ConfigurationError` at `domain.init()`.
The message names any missing DLQ methods.

---fix---

Subclass `DeadLetterQueuePort` from `protean.port.broker` and implement `dlq_list`, `dlq_get`, `dlq_replay`, `dlq_replay_all`, `dlq_purge`, `dlq_trim` and `dlq_depth`.
A broker without the capability drops its `_dlq_*` methods.
