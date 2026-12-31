---
table: adapter-authors
order: 390
---
**The database conformance suite drops its capability markers**

The suite no longer uses the `atomic_transactions`, `raw_queries`, `schema_management`, `native_json` and `native_array` markers.
It lives in `tests/conformance/database/`, and a test that needs capability flags names them with `requires` or `requires_any`.

---fix---

A custom suite that `protean test test-adapter --test-dir` runs keeps its markers, because that path selects tests by marker until its removal in 0.21.0.
When you move the suite off `--test-dir`, replace the markers with `requires` or `requires_any` and the capability flags.
