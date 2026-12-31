---
table: cli
order: 20
---
**`upgrade --check` exits 1 for warnings and 2 for errors**

`protean upgrade --check` exits 1 for warning findings and 2 for a usage or environment error.
Error messages go to stderr, and stdout stays empty under `--format json`.

---fix---

Read 1 as warnings found and 2 as a run that failed.
Check the exit code to detect an error in place of parsing stdout as JSON.
See [Exit codes](../../reference/cli/upgrade.md#exit-codes).
