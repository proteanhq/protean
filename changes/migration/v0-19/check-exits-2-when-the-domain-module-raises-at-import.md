---
table: cli
order: 30
---
**`check` exits 2 when the domain module raises at import**

When the domain module raises an error other than `ImportError` at import, `protean check` prints the error and exits 2.
The other commands that print the result envelope under `--json` print the error envelope and exit 2, except `protean verify`, which exits 3.

---fix---

Read exit code 2 from `protean check` as a domain that did not load.
See [the exit-code convention](../../reference/cli/conventions.md#the-exit-code-convention).
