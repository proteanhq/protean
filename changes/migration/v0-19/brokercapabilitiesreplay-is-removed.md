---
table: adapter-authors
order: 300
---
**`BrokerCapabilities.REPLAY` is removed**

A custom broker that declares `BrokerCapabilities.REPLAY` raises `AttributeError` where it reads the removed flag.

---fix---

Delete `REPLAY` from the broker's capabilities.
Dead-letter replay stays under `DEAD_LETTER_QUEUE` through `dlq_replay()` and `dlq_replay_all()`.
