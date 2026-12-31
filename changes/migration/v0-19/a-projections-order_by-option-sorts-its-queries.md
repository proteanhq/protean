---
table: persistence
order: 580
---
**A projection's `order_by` option sorts its queries**

A projection query with no `order_by()` call sorts by the projection's `order_by` option.
`domain.init()` raises `IncorrectUsageError` for a [value it refuses](../../reference/domain-elements/element-bases.md#projection), such as a string, an unknown name, or a value object, `list` or `dict` field.

---fix---

Remove the option, or call `order_by()` on a query that needs another order.
Pass a tuple, such as `order_by=("n",)`, in place of a string.
For a value object field, name one of its attributes by its path, such as `address__street`.
Add the identifier as the last key, such as `order_by=("status", "id")`, to page through the rows in a stable order.
