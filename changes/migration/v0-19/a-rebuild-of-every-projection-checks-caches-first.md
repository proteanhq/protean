---
table: server
order: 130
---
**A rebuild of every projection checks caches first**

`protean projection rebuild` without `--projection` and `domain.rebuild_all_projections()` raise `NotSupportedError` when a cache-backed projection has a projector and its cache lacks `CacheCapabilities.PATTERN_MATCH`.
No projection is truncated.

---fix---

Rebuild the other projections one at a time with `--projection`, or move that projection to a cache that supports `PATTERN_MATCH`.
See [Truncate projection data](../../reference/cli/data/projection.md#2-truncate-projection-data).
