---
table: server
---
**A slow HTTP request logs `status = "slow"`**

The `access.http_completed` event of a request that runs longer than `slow_handler_threshold_ms` (500 ms by default) carries `status = "slow"` in place of the `status` your app bound with `bind_event_context()`.
With `[logging.sampling]` and `always_keep_slow` on, Protean logs every such event, where 0.18 sampled it at `default_rate`.

---fix---

Bind your own value under another name, such as `order_status`.
The [`access.http_completed` fields](../../reference/logging.md#accesshttp_completed) list when Protean sets `status`.
