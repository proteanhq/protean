---
table: domain-model
order: 580
---
**A command's message id is a UUID4**

Each command gets a UUID4 message id in `metadata.headers.id`.
An event's `causation_id`, the span attribute `protean.command.id` and the CloudEvents `id` carry that UUID4.

---fix---

Read the aggregate identifier from the command's identity field, such as `command.order_id`, or from `metadata.headers.stream`.
See [Message IDs](../../reference/domain-elements/element-bases.md#message-ids).
