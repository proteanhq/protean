---
table: cli
order: 220
---
**`protean upgrade` rewrites field functions**

`protean upgrade <path>` rewrites a field function in a class body as an annotation, with `field()`, `auto()` or `timestamp()` where needed.
`protean upgrade --check <path>` reports each one as `OLD_FIELD_FUNCTION`, `INCREMENT_REMOVED`, `IDENTIFIER_NEEDS_MAX_LENGTH` or `OLD_VALUE_OBJECT_FROM_ENTITY`.
A `Custom` field becomes [`field(converter=..., serializer=...)`](#custom-becomes-fieldconverter-serializer).

---fix---

Change by hand each [field call that the command leaves](../../reference/cli/upgrade.md#field-declarations).
Review the [behaviour findings](../../reference/cli/upgrade.md#output) after a rewrite.
Replace each use of a removed [`Reference` attribute](../../reference/cli/upgrade.md#references-to-another-aggregate) with the new field.
Add `field(max_length=...)` to keep a length limit.
The stored column keeps its 255-character bound until a migration widens it.
