---
table: fields
order: 280
---
**Field defaults are checked when the class is created**

A `list`, `dict` or `set` default, a function or class as the default, or a default the field rejects raises `IncorrectUsageError` when Protean creates the class.
The default of a field function, such as `List(default=[])`, is not checked.
Some raise [later](../../concepts/internals/field-system.md#timing-of-the-default-checks) when the annotation holds an unresolved name.
`field(default_factory=f)` raises it when `f` has a parameter with no default.

---fix---

Use `field(default_factory=...)` for a mutable or computed default, and give a default the field accepts, such as <code>note: str &#124; None = None</code>.
See [`default` and `default_factory`](../../reference/fields/arguments.md#default).
