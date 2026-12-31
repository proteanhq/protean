---
table: ir-and-schemas
order: 140
---
**The IR schema is now v0.5.0, and a field's kind follows what it holds**

`protean ir check` reports a version mismatch and exits 3, and the `protean-check-staleness` hook fails.
Field entries change `kind` and `type` by the [kind and type table](#ir-field-entries-before-and-after).
A field that accepts `None` carries `"nullable": true`.
`invariants.pre` and `invariants.post` hold `{"name", "hash"}` entries in place of method names.
A field annotated with an `Enum` carries `choices` and `enum_type`.
A `has_many` field carries its declared `min_length` and `max_length`.
A generated UUID text identifier that declares no `max_length` carries `max_length` 36.
A value object held by a list or set on a command, an event or a value object joins a cluster.
Against an older baseline, `protean ir diff` can report a breaking `field_type_changed`, `field_check_tightened` or `element_removed` for unchanged code.
Under `strictness = "strict"`, it exits 1 and the `protean-check-compat` hook fails.
`protean check` can report new `UNBOUNDED_INDEXED_STRING` warnings for an indexed `bytes` field or an indexed field annotated with an `Enum` of `str` values, each with no `max_length`.
Generated schemas change for integer identifiers, generated UUID text identifiers, and `uuid.UUID`, `bytes`, set and typed `dict` fields.
On a domain whose `identity_type` is `integer`, 0.18 wrote the added `id` as a string, and the JSON Schema rejected the payload.

---fix---

Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).
Update each tool that reads `kind` or `type` from the IR by the [kind and type table](#ir-field-entries-before-and-after).
Update each tool that reads invariant names to read `name` from each entry.
Review each break that `protean ir diff` reports against the [kind and type table](#ir-field-entries-before-and-after) and [Comparing with an older IR](../../reference/compatibility/index.md#comparing-with-an-older-ir).
Take each newly flagged field out of the index, or declare a sized column for it in a [custom database model](../change-state/database-models.md) ([`UNBOUNDED_INDEXED_STRING`](../../reference/fitness-functions.md#unbounded-indexed-string)).
Register the new generated schemas with every registry and consumer that holds the old ones, including the schema of each element with an integer identifier.
For Avro or Protobuf with an integer identifier, use an identity function that returns integers of at most 64 bits ([Scalar types](../../reference/cli/schema.md#scalar-types)).
