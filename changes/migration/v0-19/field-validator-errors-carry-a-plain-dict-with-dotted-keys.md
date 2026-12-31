---
table: fields
order: 250
---
**Field validator errors carry a plain `dict` with dotted keys**

A field validator's `ValidationError` gives `e.messages` as a plain `dict[str, list[str]]`.
A list goes under the field name, and each key of a dict joins the field name with a dot, as in `{'t.code': ['has x']}`.

---fix---

Read the messages under the field name or the dotted key.
Read a key that may be absent with `e.messages.get(key, [])`.
See [`validators`](../../reference/fields/arguments.md#validators).
