Assigning or deleting a field of an event-sourced aggregate or of one of its entities outside an `@apply` method raises `IncorrectUsageError`. So do an in-place change to a `List`, `Dict` or `set` field, a change to a child list and `model_copy(update=...)`. 0.18 accepted these changes and lost them at the next load.

**Migration:** [An event-sourced aggregate refuses a field change outside `@apply`](https://docs.proteanhq.com/guides/migration/v0-19/#an-event-sourced-aggregate-refuses-a-field-change-outside-apply)
