---
table: domain-model
order: 330
---
**mypy with the plugin adds no `id` for `auto_add_id_field=False` or `abstract=True`**

With `protean.ext.mypy_plugin` enabled, the `.id` of an aggregate or entity has the type `Any` when its class statement passes `auto_add_id_field=False` or `abstract=True`, and neither the class nor a parent element has an `id`.
A declared or inherited `id` keeps its type.
In 0.18 the `.id` had the type `str` on a class that also had an element decorator.

---fix---

On such a class with `auto_add_id_field=False`, remove each read of `.id`, because the class has no `id` field at runtime.
If the class has an identifier under another name, read that field.
On such a class with `abstract=True`, keep a read of `self.id` in a method when each concrete subclass has an `id`.
If mypy then reports `[no-any-return]`, convert the value, such as `str(self.id)` for a string identity.
