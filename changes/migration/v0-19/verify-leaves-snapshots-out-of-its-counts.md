---
table: persistence
order: 430
---
**`verify()` leaves snapshots out of its counts**

On the memory and Message DB event stores, `message_count` and `stream_count` leave out snapshot streams, in `IntegrityReport` and in the output of `protean eventstore verify`.
Both numbers drop on a store that holds snapshots.

---fix---

Lower the expected counts in a test or script that compares them.
The [command reference](../../reference/cli/data/eventstore.md#output) says what each count covers.
