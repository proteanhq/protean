---
table: adapter-authors
order: 80
---
**The `adapter_conformance` pytest plugin is deprecated**

Importing `protean.integrations.pytest.adapter_conformance` emits `RemovedInProtean021Warning`.
The suite in `tests/conformance/database/` ignores the plugin's `--db-*` options and runs against the in-memory database.

---fix---

Remove the `pytest_plugins` line from `conftest.py`.
Run `protean test test-adapter --port database --provider <name>` from a source checkout.
