---
table: server
---
**A slow HTTP request logs `status = "slow"`**

A request is slow when it takes longer than `slow_handler_threshold_ms` (500 ms by default) to start a response with a status below 500.
A threshold of `0` turns this off, and no request is slow.
Its `access.http_completed` event carries `status = "slow"` in place of a `status` your app bound.
With `[logging.sampling]` on, `always_keep_slow` keeps the event.
The error rule no longer matches a `status = "failed"` that your app bound on such a request.

---fix---

Bind your own value under another name, such as `order_status`.
The [`access.http_completed` fields](../../reference/logging.md#accesshttp_completed) list when Protean sets `status`.
