---
table: server
order: 400
---
**An empty `redact` list masks the default keys**

With `redact = []` or `redact = false` under `[logging]`, or `configure_logging(redact=[])`, the values of the [default redact keys](../../reference/logging.md#default-redact-keys) are logged as `[REDACTED]`.
In 0.18 these settings turned redaction off.

---fix---

Log a value you need to read under a field name that is not a default redact key.
To turn redaction off in your own process, call `domain.configure_logging(redact=None)` before `domain.init()`.
