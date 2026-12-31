---
table: domain-model
order: 600
---
**A sync handler runs with its event as the current message**

Under `event_processing = "sync"`, each event handler, process manager and projector runs with the event it handles as `g.message_in_context`.
An event or command that the handler raises or dispatches stores the handled event's `headers.id` as its `causation_id` and the event's `correlation_id`.
In 0.18 it took the IDs of the command that raised the event, or started a new `correlation_id` when no command did.
It no longer inherits that command's deadline or `origin_stream`, and a dispatched command takes the event's stream as its `origin_stream`.
A version-conflict retry no longer stops at that deadline.
A failed invariant or a domain exception in a sync handler run outside a command logs to `protean.security`.

---fix---

Update queries and tests that expect the 0.18 sync causation chain.
The chain now matches async processing.
[Message IDs](../../reference/domain-elements/element-bases.md#message-ids) states where each ID comes from, and [ADR-0053](../../adr/0053-run-each-sync-event-handler-under-its-event.md) records the rule.
