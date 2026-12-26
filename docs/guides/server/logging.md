# Logging

Protean ships with structured logging that configures itself. When you call
`domain.init()`, every log line from framework internals, your handler code,
and the SQLAlchemy adapter goes through the same `structlog` pipeline, as JSON
in production and as colored console output in development.

The [Logging reference](../../reference/logging.md) lists every framework event
and every config key. [Logging
concepts](../../concepts/observability/logging.md) explains the design of the
wide event pattern.

---

## Quick start

```python
--8<-- "guides/server/logging/quick-start/001/domain.py:quick-start"
```

That is the whole setup. `Domain.init()` auto-detects `PROTEAN_ENV`, picks a
sensible level and format, and installs correlation injection so every log
record is queryable by `correlation_id`. When `telemetry.enabled = true`,
Protean additionally injects OpenTelemetry `trace_id`, `span_id`, and
`trace_flags` so logs line up with traces in your APM tool.

The default level and format depend on the
[environment](../../reference/logging.md#environment-defaults). To see the
framework's `DEBUG` lines, set `PROTEAN_ENV=development` or pass the global flag
before the command: `protean --log-level DEBUG <command>`.

To log from application code:

```python
--8<-- "guides/server/logging/001/domain.py:get-logger"
```

Keyword arguments become structured fields in JSON output and colored
key-value pairs in console output. Prefer keyword arguments over
f-strings so values remain queryable downstream, see [why structured
logs?](../../concepts/observability/logging.md#why-structured-logs) for the
rationale.

### What a wide event looks like

When a command handler runs, Protean emits one wide event on the
`protean.access` logger. You can
[turn off the events of completed runs in scripts](#which-processes-print-access-lines).
Under `PROTEAN_ENV=production` the renderer writes
[one JSON object](../../reference/logging.md#sample-rendered-output) with the
handler, the aggregate, the events raised, the duration and the outcome.

When a handler fails, Protean sets the level to `error` and `status` to
`"failed"`, and keeps the traceback:

```json
{
  "event": "access.handler_failed",
  "level": "error",
  "logger": "protean.access",
  "kind": "command",
  "message_type": "Payments.ChargeCard.v1",
  "handler": "ChargeCardHandler.handle_charge_card",
  "duration_ms": 842.13,
  "status": "failed",
  "error_type": "PaymentDeclined",
  "error_message": "Insufficient funds",
  "correlation_id": "req-def-456",
  "exception": "Traceback (most recent call last):\n  ..."
}
```

Running under `PROTEAN_ENV=development` swaps the JSON renderer for a
colored `ConsoleRenderer`, with the same fields inline as
`key=value` pairs. See the [Logging reference](../../reference/logging.md#proteanaccess)
for the full field list.

### Which processes print access lines

When `domain.init()` configures logging, no environment is named and nothing else
sets the log level, the level is `INFO`. Under the default scope, the process then
prints one `access.handler_completed` line each time a command handler, event
handler, query handler or projector completes in time. That includes a script that
calls `domain.process()` or `domain.dispatch()`.

`domain.init()` does not configure logging when the root logger already has a
handler, or when you
[disable auto-configuration](#disable-auto-configuration). Your own logging setup
then decides which lines print.

To keep these lines out of scripts, for commands and queries alike, set the scope
to `"server"`:

```toml
--8<-- "reference/logging/access.toml"
```

Handlers that run in the [engine](../../concepts/async-processing/engine.md) or in
an HTTP request through `DomainContextMiddleware` still print them. `protean server`
runs its handlers in the engine, and so does a script that calls `drain()` from
`protean.testing`. A slow run logs a `WARNING` line and a failed run logs an
`ERROR` line in every process, whatever the scope is.

---

## Configure via `domain.toml`

You configure logging declaratively in the `[logging]` section. A typical
production configuration:

```toml
[logging]
level = "INFO"
format = "json"
log_dir = "/var/log/myapp"
redact = ["x-internal-token"]

[logging.per_logger]
"myapp.orders" = "DEBUG"
```

Every key is optional. See the
[reference page](../../reference/logging.md#logging-config-section) for
the full key list, types, defaults, and precedence rules.

---

## Override from the CLI

Every `protean` command accepts three global flags that take precedence over
`domain.toml`. They are defined on the top-level callback, so they must precede
the subcommand:

```bash
protean --log-level DEBUG server
protean --log-format json server
protean --log-config ./logging.json server      # full dictConfig JSON
```

`--log-level` and `--log-format` change only the level and the format, and the
rest of `[logging]` still applies. `--log-config` replaces `[logging]`, so your
file has to declare the redaction filter itself. The
[reference](../../reference/logging.md#domainconfigure_logging) lists the
handlers that need a filter from you.

The [CLI flags reference](../../reference/logging.md#cli-flags) gives the
accepted values and says how each command and worker process applies the flags.

---

## Override programmatically

When `domain.toml` does not fit your case (tests, one-off scripts, embedded
domains), call `Domain.configure_logging()` directly. Explicit keyword
arguments override `domain.toml`. `Domain.configure_logging()` still reads
`PROTEAN_LOG_LEVEL` as an override for `level` unless you pass `level=`:

```python
--8<-- "guides/server/logging/002/domain.py:configure"
```

If you already called `domain.init()`, calling `configure_logging()` again
replaces the handlers and re-installs the correlation filter. This is safe
to do in tests to reset state.

---

## Enrich wide events with business context

Under the default [scope](#which-processes-print-access-lines), Protean emits
one wide event on the `protean.access` logger each time a command handler, event
handler, query handler or projector runs. The framework fills in domain context
automatically; application code adds business-specific fields with
`bind_event_context()`:

```python
--8<-- "guides/server/logging/003/domain.py:model"
--8<-- "guides/server/logging/003/domain.py:handler"
```

The framework and application fields merge into the single wide event
emitted when the handler returns. See the [reference](../../reference/logging.md#bind_event_context-unbind_event_context)
for field-reservation rules and the
[concept page](../../concepts/observability/logging.md#query-oriented-field-design)
for guidance on choosing queryable dimensions.

---

## Use structured events in application code

`get_logger()` returns a structlog logger bound to the stdlib logger of the
given name. Events are keyword arguments, not f-strings:

```python
--8<-- "guides/server/logging/001/domain.py:refund"
```

For context that should appear on every record inside a scope, use
`add_context()`:

```python
--8<-- "guides/server/logging/001/domain.py:context"
```

`add_context()` uses `contextvars`, so it propagates correctly across
`await` boundaries and thread-local scope.

---

## Control wide event volume with tail sampling

By default, Protean emits one wide event each time a command handler, event
handler, query handler or projector runs. At scale (millions of messages per day)
this can become expensive to store and query. **Tail sampling** keeps every error
and slow request (the events that actually help you debug) and samples the happy path at a configurable rate.

Enable it declaratively:

```toml
[logging.sampling]
enabled = true
default_rate = 0.05         # keep 5 % of happy-path events
always_keep_errors = true   # status="failed" / ERROR+ level
always_keep_slow = true     # status="slow"
critical_streams = ["*.Payment*", "*.Auth*"]   # fnmatch globs on message_type
```

Every kept event carries the rule that kept it and the rate of that rule, so a
log aggregator can compute the true count from sampled data. The
[reference](../../reference/logging.md#loggingsampling) has the order of the
rules, the formula and the metadata fields. The
[concept page](../../concepts/observability/logging.md#tail-sampling-keep-what-matters-at-scale)
says why tail sampling beats head sampling.

!!! warning "Keep the safety defaults on"
    Setting `always_keep_errors = false` or `always_keep_slow = false`
    combined with a low `default_rate` will silently drop the events you
    most want to see. The safety defaults stop sampling from dropping errors
    and slow events.

---

## Emit a security event

`protean.security` is a dedicated channel for invariant, validation, and
authorization failures that cross a domain boundary. Framework code emits
to this channel automatically for aggregate invariant violations and the
three `Invalid*` exceptions. To emit from application code:

```python
--8<-- "guides/server/logging/004/domain.py:security"
```

`correlation_id` and `causation_id` are auto-injected from the active
domain context. Route this logger to your SIEM with no sampling or
format filters attached so every entry is delivered intact. See the
[reference](../../reference/logging.md#proteansecurity) for the full list
of framework-emitted event types.

---

## Disable auto-configuration

When Protean is embedded inside an application that already configured its
own logging (Django, a custom server, an OS-level journald shim), set
`PROTEAN_NO_AUTO_LOGGING=1` before calling `domain.init()`:

```bash
export PROTEAN_NO_AUTO_LOGGING=1
```

Single-worker `protean server` and `protean observatory` honor
`PROTEAN_NO_AUTO_LOGGING` too: they keep any logging that your domain module
configures on import. The worker processes of a multi-worker or `--reload` run
do not read it. They apply `[logging]`, or the `--log-config` file when you
pass one.

You can then wire whichever parts of Protean's integration you want
manually:

```python
--8<-- "guides/server/logging/005/domain.py:filter"
```

Attach the correlation filter to each handler on the root logger. A filter on a
logger runs only for records logged on that logger, so a filter on the root
logger misses records from child loggers such as
`logging.getLogger("myapp.orders")`.

To add the same fields to the events of your own structlog pipeline, put
`protean_correlation_processor` in its processor chain:

```python
--8<-- "guides/server/logging/007/domain.py:structlog"
```

`Domain.init()` also detects a pre-configured root logger (handlers already
attached) and skips its auto-configuration in that case, so in many
embedded setups no env var is needed.

---

## Minimize noise in tests

In `conftest.py`:

```python
--8<-- "guides/server/logging/006/domain.py:testing"
```

This sets the root logger to WARNING and removes file handlers.

To capture a `get_logger()` event with pytest's `caplog` fixture, call
`configure_logging()` in the test and then add `caplog.handler` to the root
logger. `configure_logging()` replaces the root handlers, and caplog's handler
is one of them. A captured `get_logger()` record holds the event dict in
`record.msg`, so the test reads `record.msg["event"]` and the event's fields
from that dict:

```python
# fragment
configure_logging(level="INFO", format="json")
logging.getLogger().addHandler(caplog.handler)
get_logger("app.orders").info("order.placed", order_id="o-1")

[record] = [r for r in caplog.records if r.name == "app.orders"]
assert record.msg["event"] == "order.placed"
assert record.msg["order_id"] == "o-1"
```

---

## See also

- **[Logging reference](../../reference/logging.md)**: Every config key, every
  framework logger, every event schema. Includes the `@log_method_call`
  decorator for handler-method entry/exit tracing at DEBUG.
- **[Logging concepts](../../concepts/observability/logging.md)**: Wide events,
  query-oriented field design, backend selection, what Protean deliberately
  does not do.
- **[Correlation and Causation IDs](../observability/correlation-and-causation.md)**:
  how `correlation_id` propagates through commands, events, HTTP headers, OTel
  spans, and log records.
- **[OpenTelemetry Integration](./opentelemetry.md)**: Distributed tracing
  and how `trace_id` / `span_id` reach log records.
- **[FastAPI HTTP wide events](../fastapi/http-wide-events.md)**: One wide
  event per HTTP request, correlated with the domain-layer access log.
- **[Production Deployment](./production-deployment.md)**: Container
  deployment, supervisor configuration, multi-worker mode (see also the
  [multi-worker logging](../../reference/logging.md#multi-worker-logging)
  reference for the `QueueHandler` / `QueueListener` setup pattern).
