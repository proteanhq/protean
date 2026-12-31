---
table: server
order: 380
---
**`get_logger()` events render once**

A `get_logger()` JSON line holds the event's fields at the top level, so a query that parses the `event` field as JSON stops matching.
A `caplog` record holds the event dict in `record.msg`.
A `dict_config` handler with a plain `logging.Formatter` writes the event dict's `repr`.
A `dict_config` handler with a `structlog.stdlib.ProcessorFormatter` leaves out a field that a logging filter writes, such as `trace_id`.

---fix---

Read log fields from the top level of the line.
In tests, read `record.msg["event"]`.
Give a `dict_config` handler a `structlog.stdlib.ProcessorFormatter` with a renderer.
Pass `extra_processors=[protean_otel_processor]` to `configure_logging()` to put the trace ids on `get_logger()` lines.
[Event dicts in log records](../../reference/logging.md#event-dicts-in-log-records) gives the change to make for each kind of `QueueHandler`.
