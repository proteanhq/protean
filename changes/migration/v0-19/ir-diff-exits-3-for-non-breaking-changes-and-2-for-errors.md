---
table: cli
order: 10
---
**`ir diff` exits 3 for non-breaking changes and 2 for errors**

`protean ir diff` exits 3 for non-breaking changes only, and 2 for a usage, load or config error, with the message on stderr.
Under `strictness = "off"`, an IR that does not load exits 2.

---fix---

Accept 3 as the code for safe changes in a CI gate.
Treat 2 as a failed gate that needs fixing.
See [`protean ir diff`](../../reference/cli/ir.md#protean-ir-diff).
