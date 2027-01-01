---
table: domain-model
order: 300
---
**mypy with the plugin reports `id=` beside a declared identifier**

With `protean.ext.mypy_plugin` enabled, the `.id` of an aggregate or entity whose own class body declares an identifier with a name other than `id`, such as `pid: str = auto(identifier=True)`, has the type `Any`.
In 0.18 it had the type `str`. mypy also reports `id=` as `[call-arg]`.
In 0.18 it did not report that argument on a class with an element decorator.

---fix---

Remove the `id=` argument, which raises `ValidationError` at runtime.
Read the declared identifier, such as `order.pid`, in place of `order.id`.
The [type-checking reference](../../reference/type-checking/index.md#known-limitations) lists the identifiers the plugin does not detect.
