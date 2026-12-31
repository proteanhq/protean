---
table: server
order: 390
---
**`get_logger()` access events are sampled once**

With `[logging.sampling]` enabled, more `structlog.get_logger()` events on `protean.access` and the loggers under it reach the logs. 0.18 sampled each of them twice, so a `default_rate` of `0.5` kept a quarter and now keeps half.
At a low `default_rate`, 0.18 also dropped most slow events, failed events logged below `ERROR`, and events that match `critical_streams`.
An event on which your code sets `sampling_decision`, `sampling_rule` and `sampling_rate` is now always kept, where 0.18 sampled it.

---fix---

Lower `default_rate` if the log volume is too high.
The setting also applies to Protean's own `protean.access` and `protean.access.http` events.
Create and bind your loggers after `domain.configure_logging()` runs, because a logger bound earlier [keeps its old processor chain](../../reference/logging.md#loggers-created-before-configuration).
If your code sets `sampling_decision`, see [which events are kept](../../reference/logging.md#events-that-carry-sampling_decision).
The [sampling rules](../../reference/logging.md#loggingsampling) apply in order.
