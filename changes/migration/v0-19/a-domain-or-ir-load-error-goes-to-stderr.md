---
table: cli
order: 50
---
**A domain or IR load error goes to stderr**

When the domain or `--ir` file fails to load, `protean ir show`, `schema show`, `schema generate`, `schema render` and `docs generate` write the error to stderr and leave stdout empty.
The exit code stays 1.

---fix---

Read the error from stderr, for example with `2>&1`.
Capture stderr to keep a record, because `--log-config` handlers no longer receive the error.
