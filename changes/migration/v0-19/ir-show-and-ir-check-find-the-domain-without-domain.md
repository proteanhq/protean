---
table: cli
---
**`ir show` and `ir check` find the domain without `--domain`**

Without `--domain` and with `PROTEAN_DOMAIN` unset, `protean ir show` and `protean ir check` look for the domain from the current folder, as `protean check` does.
In 0.18 they exited 2 with a missing-option error.

---fix---

A script that passes `--domain` needs no change.
When `PROTEAN_DOMAIN` is set, both commands load the domain it names and ignore `--domain`, as in 0.18.
See [Domain Discovery](../../reference/cli/project/discovery.md) for the search order.
