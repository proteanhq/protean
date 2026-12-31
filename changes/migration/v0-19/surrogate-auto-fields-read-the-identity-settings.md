---
table: fields
order: 80
---
**Surrogate `auto()` fields read the identity settings**

An `auto()` field without `identifier=True` generates its value from the domain's identity settings.
The default domain still generates UUID text.
A custom strategy, function or type can give another value.

---fix---

Check code and stored data that depend on the UUID form.
Pass an explicit surrogate key when an existing record must keep its value.
See [`auto()`](../../reference/fields/simple-fields.md#auto).
