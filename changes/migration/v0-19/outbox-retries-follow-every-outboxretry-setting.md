---
table: server
order: 20
---
**Outbox retries follow every `[outbox.retry]` setting**

The first retry of a failed publish waits half as long as in 0.18.
The longest wait is 60 seconds by default, where 0.18 stopped at 3600.
The outbox processor raises `ConfigurationError` at startup for an unknown key or an out-of-range value under `[outbox.retry]`.

---fix---

Set `base_delay_seconds`, `backoff_multiplier` and `max_backoff_seconds` to the schedule you want, and `jitter = false` for exact waits.
Correct or remove each key the startup error names.
The [`outbox` reference](../../reference/configuration/index.md#outbox) gives the wait after each failure and the range of each key.
