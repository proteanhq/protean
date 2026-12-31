---
table: cli
order: 200
---
**`protean upgrade-check` is now `protean upgrade --check`**

`protean upgrade-check` is removed.
`protean upgrade --check <path>` lists old forms as `warning` findings and exits `1`.
It runs the readiness checks only with `--domain`.

---fix---

Change scripts and CI jobs to `protean upgrade --check . --domain=my_app`.
Pass `--domain` with `--opportunities` or `--pinned-version` too.
See the [`protean upgrade` reference](../../reference/cli/upgrade.md).
