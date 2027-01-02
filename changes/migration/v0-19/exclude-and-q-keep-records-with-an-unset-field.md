---
table: persistence
---
**`exclude` and `~Q` keep records with an unset field**

`exclude(...).delete()` and `exclude(...).update(...)` also change records whose field is unset on the memory adapter and the SQL databases.
Queries with `exclude()` or `~Q` return those records too.
`exclude(country__in=["US", None])` returned nothing on a SQL database, and now returns every record outside the US.
On PostgreSQL, `exclude(tags__any="x")` also returns a row whose list holds `None` and no `"x"`, such as `["a", None]`.

---fix---

Add `.filter(country__isnull=False)` to the query to reach only records with a value.
On a `dict` or list field, `isnull=False` also keeps a row that [stores `None` as JSON `null`](../../reference/fields/container-fields.md#none-in-a-json-list), and it keeps a list that holds a `None` item.
For such a field, read the records, choose the ones to change in Python, and pass their identifiers to `.filter(id__in=[...])` before `update()` or `delete()`.
[Negated conditions](../../reference/api/queryset.md#negated-conditions) states the rule.
