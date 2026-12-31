---
table: server
order: 110
---
**A cache's config no longer gains a `"cache"` key**

Reading the `"cache"` key of `domain.config["caches"][<name>]` raises `KeyError`.

---fix---

Read the `"provider"` key, or check [`domain.caches[<name>].capabilities`](../../reference/adapters/cache/index.md#capabilities) for the behaviour you need.
