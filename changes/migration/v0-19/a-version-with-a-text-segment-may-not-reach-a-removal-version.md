---
table: ir-and-schemas
---
**A version with a text segment may not reach a `removal` version**

`diff_ir()` and `classify_changes()` no longer rate the removal of a deprecated field or published event as expected when the first segments that differ between `current_version` and `removal` are not both numbers.
0.18 compared two text segments as text, and rated the removal as expected for `v9.9` against `v2.3`.
0.18 did the same for `2.3.post1` and `2.3.0rc1` against `2.3`.

---fix---

Pass a `current_version` of numbers only, such as `"2.3"`, and write `removal` the same way.
See [Deprecation grace](../../reference/compatibility/index.md#evolution-aware-classification).
