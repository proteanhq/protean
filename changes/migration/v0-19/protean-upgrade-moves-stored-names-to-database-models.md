---
table: cli
order: 230
---
**`protean upgrade` moves stored names to database models**

`protean upgrade <path>` moves `schema_name`, `Index.from_sql(...)` and the `referenced_as` of a field function from an element to its database models.
`protean upgrade --check <path>` reports `OLD_REFERENCED_AS`, `OLD_ELEMENT_SCHEMA_NAME` and `OLD_ELEMENT_RAW_INDEX` for them.

---fix---

[Check the result](#check-the-result) after a rewrite.
