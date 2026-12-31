---
table: fields
order: 290
---
**`error_messages` texts are keyed by the argument that declares the check**

An `error_messages` key that names no check of the field, a text with an unknown placeholder or a literal brace raises `IncorrectUsageError` when the class is created.
A field's `error_messages` text now replaces the default message.

---fix---

Rename `invalid` to `type` and `invalid_choice` to `choices`.
Remove keys for checks the field does not declare.
Write `{{` and `}}` for a literal brace.
See [`error_messages`](../../reference/fields/arguments.md#error_messages).
