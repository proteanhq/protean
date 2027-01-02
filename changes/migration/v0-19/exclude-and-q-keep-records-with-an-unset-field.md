---
table: persistence
---
**`exclude` and `~Q` keep records with an unset field**

`exclude(...).delete()` and `exclude(...).update(...)` also change records whose field is unset on the memory adapter and the SQL databases.
Queries with `exclude()` or `~Q` return those records too.
`exclude(country__in=["US", None])` returned nothing on a SQL database, and now returns every record outside the US.

---fix---

Add `.filter(country__isnull=False)` to the query to reach only records with a value.
[Negated conditions](../../reference/api/queryset.md#negated-conditions) states the rule.
