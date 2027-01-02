---
table: cli
---
**`protean eventstore dlq replay` records a command's idempotency key**

When the replay of a command handler succeeds, the command's idempotency key is recorded as `success`.
Until the entry's TTL ends, `domain.process()` treats a repeat of the key as a duplicate, and the command handler's subscription skips the command when it reads it again.
In 0.18 a replay left the key's entry unchanged.

---fix---

Give a command a new idempotency key to submit it again after a successful replay.
See [`protean eventstore dlq replay`](../../reference/cli/data/eventstore-dlq.md#protean-eventstore-dlq-replay).
