---
table: cli
order: 40
---
**A domain module's output during a CLI load goes to stderr**

Output that a domain module or a custom lint rule writes to stdout goes to stderr while a CLI command, such as `protean check` or `protean ir show`, or an MCP tool loads the domain.
`protean server`, `protean shell` and `protean observatory` leave it on stdout.

---fix---

Read a domain module's printed output from stderr, for example with `2>&1` or `2>domain.log`.
See [Clean stdout](../../reference/cli/conventions.md#clean-stdout).
