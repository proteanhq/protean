---
table: cli
---
**`ir show` and `ir check` find the domain without `--domain`**

Without `--domain`, `protean ir show` and `protean ir check` look for the domain from the current folder, as `protean check` does.
In 0.18 they exited 2 with a missing-option error.

---fix---

Keep `--domain` in a script that passes it, because an explicit value still selects the domain.
See [Domain Discovery](../../reference/cli/project/discovery.md) for the search order.
