---
table: domain-model
order: 610
---
**List, dict and set values of value objects and messages refuse in-place changes**

On a value object, an event, a command or a query, an in-place change to a list, dict or set field value raises `IncorrectUsageError`, at any depth and with the message that assignment to the field raises.
So does assigning a field of an event, a command or a query built with `model_construct()`.
A nested value that a process manager takes from one can raise it too.
`type(swatch.colors) is list` returns `False`, and a serializer that selects by exact type rejects the value, so `yaml.safe_dump(swatch.colors)` raises `RepresenterError`.
A tuple or an `OrderedDict` in a `List()` field with no `content_type` is stored as it is.

---fix---

Build the new value and create a new element with it.
On a value object, call `replace()`, as in `swatch.replace(colors=[*swatch.colors, "blue"])`.
To change a copy, call `list()`, `dict()`, `set()` or `copy.copy()` on the value, or `copy.deepcopy()` to change nested values too.
Use `isinstance()` in place of `type(...) is list`, `type(...) is dict` or `type(...) is set` checks on these values.
Pass `to_dict()` output, or a `copy.deepcopy()` of the value, to a serializer that selects by exact type.
[In-place changes](../../reference/fields/container-fields.md#in-place-changes) lists the process manager cases and the calls that still change the value.
