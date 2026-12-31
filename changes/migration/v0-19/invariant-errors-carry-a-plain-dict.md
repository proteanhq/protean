---
table: domain-model
order: 450
---
**Invariant errors carry a plain `dict`**

A `ValidationError` from an invariant on an existing entity or aggregate carries `messages` as a plain `dict`.
Reading an absent key raises `KeyError`.

---fix---

Read a key that may be absent with `e.messages.get(key, [])`.
