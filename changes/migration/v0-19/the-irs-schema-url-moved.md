---
table: ir-and-schemas
order: 70
---
**The IR's `$schema` URL moved**

New IR files name `https://docs.proteanhq.com/assets/ir/v{X}/schema.json` as `$schema`, and each IR schema file has the same URL as its `$id`.

---fix---

None.
If a tool of yours matches the `$schema` value, make it accept both URLs.
`protean ir check` and `protean ir diff` [ignore the key](../../reference/cli/ir.md#protean-ir-show).
