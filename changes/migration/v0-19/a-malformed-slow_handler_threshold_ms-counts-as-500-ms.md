---
table: server
order: 440
---
**A malformed `slow_handler_threshold_ms` counts as 500 ms**

With a [`slow_handler_threshold_ms`](../../reference/logging.md#logging-config-section) that is not a number, such as an empty string from an unset environment variable, a handler run logs its access line as with the default of `500`, and a run over 500 ms logs at `WARNING`.
With [`[logging.access] scope = "server"`](../../reference/logging.md#loggingaccess), a run that succeeds within 500 ms still logs none, unless the engine or `DomainContextMiddleware` started it.
In 0.18, a run inside a domain context logged no access line with such a value, unless the run failed.

---fix---

Set `slow_handler_threshold_ms` to a number, or to `0` to turn off slow-handler lines.
