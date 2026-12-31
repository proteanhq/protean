---
table: ir-and-schemas
order: 20
---
**Generated JSON Schema and Avro files refer to each other**

A validator or parser that loads one generated file alone fails.
`protean schema generate --format json` and `--format avro` write a `$ref` or a full record name for each value object and entity that has its own file.

---fix---

Give the JSON Schema validator every file of the tree.
Parse referenced Avro files first, such as with fastavro's `load_schema_ordered()`.
See [References between written files](../../reference/cli/schema.md#references-between-written-files) for the types that a file still defines.
