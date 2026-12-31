---
table: server
order: 220
---
**`retention_maxlen` is removed**

A `retention_maxlen` key in server config is ignored, a profile that sets it raises `ConfigurationError` at startup, and `retention_maxlen=` in code raises `TypeError`.
Each subscription now trims its stream after every batch, so a handler added in a later deploy does not see entries already trimmed.

---fix---

Delete every `retention_maxlen` setting and argument.
Delete a consumer group whose handler is gone with `XGROUP DESTROY`, because a group that never read stops every trim of its stream.
[Stream retention](../../reference/server/subscription-types.md#stream-retention) states which entries the trim removes and which streams it skips.
