---
table: domain-model
order: 480
---
**An event-sourced aggregate refuses a field change outside `@apply`**

Changing an event-sourced aggregate or one of its entities outside an `@apply` method raises `IncorrectUsageError`.
The rule covers a field assignment or deletion, an in-place change to a list, dict or set field, a call that adds or removes a child, and `model_copy(update=...)`.
Linking a child under a parent outside its aggregate raises it too. 0.18 accepted the change and did not save it.
An identifier, frozen-field or status error outside `@apply` changes from `InvalidOperationError` or `ValidationError` to `IncorrectUsageError`.

---fix---

Delete the assignment when the event's `@apply` method sets the field, because a method that sets it before it raises the event raises at the assignment.
Otherwise raise an event and change the field in its `@apply` method.
In a test, build the state by raising events.
`protean check` reports the writes it can match as [`ES_STATE_CHANGED_OUTSIDE_APPLY`](../../reference/fitness-functions.md#es-state-changed-outside-apply).
The [`Aggregate` reference](../../reference/domain-elements/element-bases.md#aggregate) states the rule.
