---
table: domain-model
order: 310
---
**pyright and mypy report a call that leaves out a required field**

For a class that extends a Protean base, pyright and mypy can report a constructor call that leaves out a required field, with or without `protean.ext.mypy_plugin`.
They also report a call that passes a field declared with `field(init=False)`.

---fix---

Pass the required field in the call, or give the field a default.
Remove the argument for a field declared with `init=False`.
The type-checking reference states [which fields each checker requires](../../reference/type-checking/index.md) and [which keywords a subclass must pass](../../reference/type-checking/index.md#element-members).
