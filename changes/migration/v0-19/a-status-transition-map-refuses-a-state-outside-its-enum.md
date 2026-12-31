---
table: fields
order: 200
---
**A transition map refuses a state outside its Enum**

A `transitions` map that names a state outside the field's Enum, or a member of another Enum, raises `IncorrectUsageError` when Python creates the class.
A value that is not a mapping from each state to a list of states raises too.

---fix---

Correct each state to a member of the field's Enum, or remove it.
Remove a `transitions` value that is not a mapping, such as `[]`.
See [the rules for a `transitions` map](../../reference/fields/simple-fields.md#transitions-on-field).
