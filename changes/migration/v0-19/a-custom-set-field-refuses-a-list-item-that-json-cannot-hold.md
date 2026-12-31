---
table: persistence
order: 680
---
**A set field refuses a converted item that JSON cannot hold**

`update_all()` and a save raise `IncorrectUsageError` when the [`serializer`](../../reference/fields/custom-fields.md#serializer) of a set's item type returns a value that does not fit its return annotation.
An example is a dict with a NaN from a serializer declared `-> dict[str, Any]`.

---fix---

Return a value that JSON can hold from the serializer, or remove the item before the call.
