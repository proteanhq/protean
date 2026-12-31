---
table: fields
order: 300
---
**`StdlibDatetime` and `OptionalStdlibDatetime` are removed**

Importing `StdlibDatetime` or `OptionalStdlibDatetime` from `protean.utils` raises `ImportError`.

---fix---

Annotate the field `datetime` or <code>datetime &#124; None</code>.
