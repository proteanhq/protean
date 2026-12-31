---
table: adapter-authors
order: 100
---
**`get_generic_test_dir()` is deprecated**

`protean.testing.get_generic_test_dir()` emits `RemovedInProtean021Warning` on each call and returns `tests/conformance/database/`.
It is removed in 0.21.0.

---fix---

Run `protean test test-adapter --provider <name>` from a source checkout.
