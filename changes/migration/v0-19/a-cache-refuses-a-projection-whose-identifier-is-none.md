---
table: domain-model
order: 40
---
**A cache refuses a projection whose identifier is `None`**

`Cache.add()` and `Cache.remove()` raise `IncorrectUsageError` for a projection whose identifier is `None`.
In 0.18, a projection declared `Auto(identifier=True, default=None)` could hold `None`, and every such projection of one class shared one cache entry.

---fix---

Pass the identifier when you create the projection.
Or declare the identifier as `pid: str = auto(identifier=True)`, so that Protean generates it.
See [`Projection`](../../reference/domain-elements/element-bases.md#projection).
