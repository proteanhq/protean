---
table: adapter-authors
order: 210
---
**A DAO class receives stored names only**

The `DAO` service translates each name before it calls the adapter's DAO class.
The criteria, `F` references, `order_by`, `fields`, `values` and `HoldBack` hold stored names.
`_entity_to_dict()` on a database model returns a dict keyed by stored name.

---fix---

Remove any code in the DAO class that translates a name.
In a `to_records()` override, keep the translation, because `fields` holds domain names there.
In a `from_entity()` that builds a row from `_entity_to_dict()`, read each value under its stored name.
