# Logging

Factual reference for Protean's structured logging system. For task-oriented instructions see the [Logging guide](https://docs.proteanhq.com/dev/guides/server/logging/index.md); for design rationale see the [Logging concepts](https://docs.proteanhq.com/dev/concepts/observability/logging/index.md) page.

______________________________________________________________________

## `[logging]` config section

`domain.toml`:

```
[logging]
level = "INFO"
format = "auto"
log_dir = ""
log_file_prefix = "protean"
max_bytes = 10485760
backup_count = 5
slow_handler_threshold_ms = 500
slow_query_threshold_ms = 100
slow_query_truncate_chars = 500
redact = ["password", "token", "secret", "api_key", "authorization", "cookie", "session", "csrf"]

[logging.per_logger]
"protean.server.engine" = "WARNING"
```

| Key                         | Type      | Default                     | Description                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| --------------------------- | --------- | --------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `level`                     | str       | `""` (environment default)  | Root log level. `DEBUG`, `INFO`, `WARNING`, `ERROR`, or `CRITICAL`. Empty = use the environment-based default.                                                                                                                                                                                                                                                                                                                                 |
| `format`                    | str       | `"auto"`                    | Output format. `"json"` forces JSON; `"console"` forces colored console; `"auto"` picks based on `PROTEAN_ENV`.                                                                                                                                                                                                                                                                                                                                |
| `log_dir`                   | str       | `""`                        | Directory for rotating file handlers. Empty disables file logging, leaving only the console handler.                                                                                                                                                                                                                                                                                                                                           |
| `log_file_prefix`           | str       | `"protean"`                 | Prefix for log file names. Produces `<prefix>.log` and `<prefix>_error.log`.                                                                                                                                                                                                                                                                                                                                                                   |
| `max_bytes`                 | int       | `10485760` (10 MB)          | Max size per rotating log file before rotation.                                                                                                                                                                                                                                                                                                                                                                                                |
| `backup_count`              | int       | `5`                         | Number of rotated files to retain.                                                                                                                                                                                                                                                                                                                                                                                                             |
| `slow_handler_threshold_ms` | float     | `500`                       | Duration in ms above which a handler emits a `protean.perf.slow_handler` WARNING and the wide event is tagged `status="slow"`. An HTTP request with a longer `http_duration_ms` and a status below 500 gets the same tag on its [wide event](#accesshttp_completed), with no `protean.perf` WARNING. Set to `0` to disable the tag for handlers and HTTP requests. A value that is not a number, or is too large for a float, counts as `500`. |
| `slow_query_threshold_ms`   | float     | `100`                       | Duration in ms above which a SQLAlchemy query emits a `protean.adapters.database.sqlalchemy.slow_query` WARNING.                                                                                                                                                                                                                                                                                                                               |
| `slow_query_truncate_chars` | int       | `500`                       | Max SQL statement length in the slow-query log event. Trailing characters are replaced with `...`. `0` disables truncation.                                                                                                                                                                                                                                                                                                                    |
| `redact`                    | list[str] | see [Redaction](#redaction) | Additional keys (case-insensitive) to mask with `[REDACTED]`. Unioned with the built-in defaults, never replaces them. `redact = []` masks the defaults alone.                                                                                                                                                                                                                                                                                 |
| `per_logger`                | table     | `{}`                        | Map of logger name → level. Applied after the global setup so individual loggers can be tuned.                                                                                                                                                                                                                                                                                                                                                 |

Console logs go to stderr

The console handler writes to **stderr**, not stdout. This keeps stdout clean for the machine-readable output that CLI commands emit there (for example the JSON from `protean ir show` and `protean schema show --raw`), so that output stays safe to pipe. Container runtimes capture stderr alongside stdout, so server log collection is unaffected.

The three slow-handler and slow-query keys come from the domain of the active domain context. When no domain context is active, the source depends on the code that reads the key:

- **Query handler that `domain.dispatch()` runs**: the domain it is called on.
- **Wide event of an HTTP request that matches no domain**: the domain with the longest prefix in the middleware's `route_domain_map`.
- **Any other code**: the defaults.

### `[logging.sampling]`

Opt-in tail sampling for `protean.access` wide events. Disabled by default, so Protean keeps every wide event that [`scope`](#loggingaccess) lets through. When wide-event volume becomes a cost concern at scale, enable sampling.

```
[logging.sampling]
enabled = true
default_rate = 0.05
always_keep_errors = true
always_keep_slow = true
critical_streams = ["*.Payment*", "*.Auth*"]
```

| Key                  | Type      | Default | Description                                                                                                                                                                                                                                      |
| -------------------- | --------- | ------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `enabled`            | bool      | `false` | Master switch. When `false`, no sampling is applied and every event is kept.                                                                                                                                                                     |
| `default_rate`       | float     | `0.05`  | Fraction of happy-path events kept (0.0–1.0). Applied after the always-keep rules.                                                                                                                                                               |
| `always_keep_errors` | bool      | `true`  | Keep events with `status="failed"` or emitted at level `ERROR` / `CRITICAL` / `FATAL`.                                                                                                                                                           |
| `always_keep_slow`   | bool      | `true`  | Keep handler and HTTP events with `status="slow"` (duration exceeded `slow_handler_threshold_ms`).                                                                                                                                               |
| `critical_streams`   | list[str] | `[]`    | `fnmatch` glob patterns matched against `message_type` (case-sensitive). `message_type` is the full type string, such as `Billing.PaymentCaptured.v1`, so start a pattern with `*.` to match on the class name. Matching events are always kept. |

Rules apply in this order; first match wins:

1. `always_keep_errors`: Kept with `sampling_rule="error"`.
1. `always_keep_slow`: Kept with `sampling_rule="slow"`.
1. `critical_streams` glob match, kept with `sampling_rule="critical_stream"`.
1. Random sampling at `default_rate`, kept with `sampling_rule="random"`.
1. Otherwise dropped.

Every event that sampling keeps carries three sampling-metadata fields. Two kinds of `structlog.get_logger()` event can lack them in the output: an event on which your code sets `sampling_decision`, and an event from a logger with an [old processor chain](#loggers-created-before-configuration). Aggregators use the fields to compute accurate throughput, `actual_count = sampled_count / sampling_rate`:

| Field               | Type    | Values                                                      |
| ------------------- | ------- | ----------------------------------------------------------- |
| `sampling_decision` | `str`   | Always `"kept"`. Dropped events never reach a handler.      |
| `sampling_rule`     | `str`   | `"error"`, `"slow"`, `"critical_stream"`, or `"random"`.    |
| `sampling_rate`     | `float` | `1.0` for always-kept rules; `default_rate` for `"random"`. |

Sampling applies to the `protean.access` and `protean.access.http` loggers. A stdlib record on any other logger, including one nested under `protean.access`, reaches the handlers unsampled. A `structlog.get_logger()` event on `protean.access` or a logger under it is sampled once, in the structlog chain. The two exceptions are a logger with an old processor chain and an event that already carries `sampling_decision`.

Sampling settings are process-wide. Each `Domain.configure_logging()` call replaces the sampling settings of the call before it, for every domain in the process. A call with sampling disabled removes them.

See [Logging concepts → Tail sampling](https://docs.proteanhq.com/dev/concepts/observability/logging/#tail-sampling-keep-what-matters-at-scale) for the design rationale.

#### Loggers created before configuration

Create and bind your loggers after `domain.configure_logging()` runs. A logger keeps its old processor chain when your code binds it before that call, or first uses it between an earlier `configure_logging()` call and that call. Sampling can then drop its slow events, its failed events below level `ERROR`, and its events that match `critical_streams`. The events it keeps can lack the sampling fields in the output.

When the earlier call enabled sampling, the old chain still samples by the earlier call's settings. The sampling filter keeps every event that the old chain sampled and kept, whatever the later call's settings are. Call `structlog.get_logger()` again to get a logger with the new chain.

#### Events that carry `sampling_decision`

Leave `sampling_decision` for Protean to set. When your code sets it on a `structlog.get_logger()` event, the output holds only the sampling fields you set, and the logger's name determines which events are kept:

| Logger                                  | Event kept                                                                                                                                                                  |
| --------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `protean.access`, `protean.access.http` | Always, when your code also sets `sampling_rule` and `sampling_rate`. Otherwise at level `ERROR` or above with `always_keep_errors` on, and at `default_rate` for the rest. |
| Any other logger under `protean.access` | Always.                                                                                                                                                                     |

### `[logging.access]`

Sets which handler runs log a line when they complete in time.

```
[logging.access]
scope = "server"
```

| Key     | Type | Default    | Description                                                                                                                                                                                                                                                                                                                                                               |
| ------- | ---- | ---------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `scope` | str  | `"always"` | `"always"` logs the INFO [`access.handler_completed`](#proteanaccess) event in every process. `"server"` logs it only for handlers that run in the [engine](https://docs.proteanhq.com/dev/concepts/async-processing/engine/index.md) or in an HTTP request through [`DomainContextMiddleware`](https://docs.proteanhq.com/dev/guides/fastapi/http-wide-events/index.md). |

`protean server` runs its handlers in the engine. So does a script or a test that calls `drain()` from `protean.testing`, and its handlers log under `"server"` too.

Under `"server"`, these handler runs log no INFO line:

- A run that a WebSocket endpoint starts. `DomainContextMiddleware` covers HTTP requests only.
- A run that a script starts with `domain.process()` or `domain.dispatch()`.
- A projector run in a rebuild, from `protean projection rebuild` or `domain.rebuild_projection()`.
- A run in a thread that your code starts with `threading.Thread` or `loop.run_in_executor()`, even during a request or an engine run. Neither call copies context variables to the new thread. `asyncio.to_thread()` copies them, so a run in its thread logs the line.

The `scope` of the active domain context applies. When no domain context is active, `domain.dispatch()` applies the `scope` of the domain it is called on. For example, `orders.dispatch()` called inside `shipping.domain_context()` applies the `scope` of `shipping`.

`scope` does not apply to slow runs, failed runs or the [`protean.access.http`](#proteanaccesshttp) events. When sampling is on, it applies to the events that `scope` lets through.

`domain.init()` raises `ConfigurationError` for any other `scope` value, and when `access` is not a table.

### `[logging.http]`

Controls HTTP-layer wide event emission by [`DomainContextMiddleware`](https://docs.proteanhq.com/dev/guides/fastapi/http-wide-events/index.md). Enabled by default; the middleware writes one wide event per HTTP request to the `protean.access.http` logger.

```
[logging.http]
enabled = true
exclude_paths = ["/healthz", "/readyz", "/metrics"]
log_request_headers = false
log_response_headers = false
```

| Key                    | Type      | Default | Description                                                                                                                        |
| ---------------------- | --------- | ------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| `enabled`              | bool      | `true`  | Master switch for HTTP wide event emission.                                                                                        |
| `exclude_paths`        | list[str] | `[]`    | Request paths (exact match) that never emit a wide event. Use for liveness probes, static assets, or high-volume health endpoints. |
| `log_request_headers`  | bool      | `false` | Include the incoming request headers dict in the wide event. Redaction applies.                                                    |
| `log_response_headers` | bool      | `false` | Include the outgoing response headers dict in the wide event. Redaction applies.                                                   |

Explicit keyword arguments to the `DomainContextMiddleware` constructor (`emit_http_wide_event=`, `exclude_paths=`, `log_request_headers=`, `log_response_headers=`) override these values for that middleware instance.

### Precedence

Effective values are resolved in this order (first match wins):

1. Explicit keyword arguments to `Domain.configure_logging()` (or `configure_logging()` directly)
1. `PROTEAN_LOG_LEVEL` environment variable (for `level` only)
1. `domain.toml [logging]` section
1. Environment-based defaults (see below)

### Environment defaults

When `level` is empty and `PROTEAN_LOG_LEVEL` is unset, Protean picks a default from `PROTEAN_ENV` (falling back to `ENV` / `ENVIRONMENT`):

| `PROTEAN_ENV`               | `level` default | `format` default |
| --------------------------- | --------------- | ---------------- |
| `development`               | `DEBUG`         | colored console  |
| `production`                | `INFO`          | JSON             |
| `staging`                   | `INFO`          | JSON             |
| `test`                      | `WARNING`       | colored console  |
| (unset, or any other value) | `INFO`          | colored console  |

Only an explicit `development` environment selects `DEBUG`. To see the framework's `DEBUG` lines with no environment set, set `PROTEAN_ENV=development` or `PROTEAN_LOG_LEVEL=DEBUG`, pass the global flag as `protean --log-level DEBUG <command>`, or set `level = "DEBUG"` under `[logging]` in `domain.toml`.

At `INFO`, Protean holds the `protean.core` and `protean.adapters` loggers at `WARNING`, so their `INFO` lines, such as `Executing use case`, do not show.

______________________________________________________________________

## CLI flags

Every `protean` command accepts three global logging flags, evaluated in the root callback before any subcommand runs:

| Flag           | Values            | Behavior                                                                                                                                   |
| -------------- | ----------------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| `--log-level`  | `DEBUG`           | `INFO`                                                                                                                                     |
| `--log-format` | `auto`            | `console`                                                                                                                                  |
| `--log-config` | path to JSON file | Applies the JSON as a `logging.config.dictConfig`. Mutually exclusive with `--log-level` / `--log-format`: when present, they are ignored. |

The `--debug` flag on `protean server` and `protean observatory` was removed in v0.17.0. Use the global `--log-level DEBUG` flag instead (for example, `protean --log-level DEBUG server`).

`protean server` and `protean observatory` call `Domain.configure_logging()` once the domain loads. `--log-level` and `--log-format` are passed to it as overrides, so the rest of `[logging]` (`redact`, `per_logger`, sampling, and the correlation and OpenTelemetry processors) still applies. With `--log-config`, or with `PROTEAN_NO_AUTO_LOGGING` set, the two commands skip the `Domain.configure_logging()` call. `Domain.init()` still auto-configures from `[logging]` when the root logger has no handlers. A `dictConfig` that leaves the root logger without handlers therefore also gets the `[logging]` setup.

Other commands, such as `protean shell`, do not call `Domain.configure_logging()`. When one of the three global flags is used with such a command, the root logger has handlers, so `Domain.init()` skips its auto-configuration and `[logging]` is not applied.

In multi-worker (`--workers N`) and `--reload` runs, the three flags also reach every worker process. Each worker applies them the same way the parent does: `--log-level` and `--log-format` override the level and the format of `[logging]`, and `--log-config` replaces `[logging]`. A worker started after a reload gets the same flags.

With `--workers N`, each worker sends the records that reach its root logger to the supervisor, which writes them with its own handlers. A `dictConfig` that puts handlers on a named logger is different: every worker opens those handlers itself. Do not put a file handler on a named logger in a multi-worker run, because every worker then writes to and rotates the same file. Put file handlers on the root logger.

The three flags also reach the process that the `validate`, `check` and `introspect` tools of [`protean mcp`](https://docs.proteanhq.com/dev/reference/cli/runtime/mcp/index.md) start on each call. That process applies the flags before it imports the domain. With no flag, it calls `configure_logging()` with no arguments, as the server does.

With `--log-level`, `--log-format` or no flag, the root logger of that process has handlers. The three tools then do not apply `[logging]`, `redact` included. To mask fields in the log lines of `protean mcp`, declare a `ProteanRedactionFilter` in a `--log-config` file.

With `--log-config`, the server and the process of each call open the handlers of the `dictConfig` separately. Use a `logging.StreamHandler` for `protean mcp`, because a file handler then has more than one process writing to its file:

- **`FileHandler` with mode `x`**: the server creates the file. Every call to the three tools then fails, because the file exists.
- **`FileHandler` with mode `w`**: every call erases the lines already in the file.
- **`RotatingFileHandler`**: on Linux and macOS, when the process of a call rotates the file, the server keeps writing to the renamed file. Later rotations can delete that file.

______________________________________________________________________

## Environment variables

| Variable                  | Purpose                                                                                                                                                                                                                                                | Accepted values                                                                                                                                                                              |
| ------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `PROTEAN_ENV`             | Deployment environment; drives default level and format.                                                                                                                                                                                               | `development`, `staging`, `production`, `test` (case-insensitive). Falls back to `ENV`, then `ENVIRONMENT`. When all three are unset, the level is `INFO` and the format is colored console. |
| `PROTEAN_LOG_LEVEL`       | Overrides the resolved level (but not an explicit `level` kwarg).                                                                                                                                                                                      | Same as `--log-level`.                                                                                                                                                                       |
| `PROTEAN_NO_AUTO_LOGGING` | Disables `Domain.init()` auto-configuration. `protean server` and `protean observatory` also skip their `Domain.configure_logging()` call, so logging you set up yourself stays in place. Multi-worker and `--reload` worker processes do not read it. | `1` or `true` (case-insensitive). Anything else is ignored.                                                                                                                                  |

______________________________________________________________________

## Public API

### `configure_logging`

```
from protean.utils.logging import configure_logging

configure_logging(
    level=None,
    format="auto",
    log_dir=None,
    log_file_prefix=None,
    max_bytes=10 * 1024 * 1024,
    backup_count=5,
    extra_processors=None,
    per_logger=None,
    dict_config=None,
    redact=None,
)
```

Installs handlers, configures structlog, and puts a `ProcessorFormatter` on each handler. The formatter renders `get_logger()` events and stdlib `logging.getLogger()` records with the same renderer. Its `foreign_pre_chain` adds the logger name, level and timestamp to a stdlib record. A direct call does not read `domain.toml`.

| Parameter          | Type             | Default | Description              |
| ------------------ | ---------------- | ------- | ------------------------ |
| `level`            | \`str            | None\`  | `None`                   |
| `format`           | \`"auto"         | "json"  | "console"\`              |
| `log_dir`          | \`str            | Path    | None\`                   |
| `log_file_prefix`  | \`str            | None\`  | `"protean"`              |
| `max_bytes`        | `int`            | `10 MB` | Rotation size.           |
| `backup_count`     | `int`            | `5`     | Number of rotated files. |
| `extra_processors` | \`list           | None\`  | `None`                   |
| `per_logger`       | \`dict[str, str] | None\`  | `None`                   |
| `dict_config`      | \`dict           | None\`  | `None`                   |
| `redact`           | \`list[str]      | None\`  | `None`                   |

### `Domain.configure_logging`

```
domain.configure_logging()  # settings from domain.toml [logging]
domain.configure_logging(level="DEBUG", format="json")  # explicit values win
```

Merges `domain.toml [logging]` with explicit kwargs, calls `configure_logging()`, and installs:

- `ProteanCorrelationFilter` on the root stdlib logger and on each of its handlers
- `protean_correlation_processor` on the structlog pipeline
- `OTelTraceContextFilter` + `protean_otel_processor` when `telemetry.enabled = true`
- `TailSamplingProcessor` on the structlog pipeline, and a `TailSamplingFilter` on each of the `protean.access` and `protean.access.http` loggers, when `logging.sampling.enabled = true`

Idempotent. Calling it again replaces the handlers and adds no duplicate of the root filters. Each call removes every `TailSamplingFilter` from the two access loggers, including one you attached yourself. When sampling is enabled, the new filter takes the position of the first one removed. When there was none, it goes before the first `ProteanRedactionFilter` on the logger, or last.

The structlog processors in `protean.integrations.logging` take and return a `MutableMapping[str, Any]`, the event dict type that structlog declares. `make_redaction_processor()` returns a processor of the same type.

The filters go on the handlers the root logger has at the time of the call. Add them yourself to these handlers:

- a handler your application adds to the root logger afterwards
- a handler your `dictConfig` puts on a named logger or on a logger that sets `propagate = False`

The file you pass to `--log-config` has to declare `ProteanRedactionFilter` itself when you need redaction, because the flag passes no `redact` list. A later direct call to `configure_logging()` replaces the root handlers and leaves the new ones without the correlation filter. Call `Domain.configure_logging()` again to attach it.

### `get_logger`

```
from protean.utils.logging import get_logger

logger = get_logger(__name__)
logger.info("order_placed", order_id="ord-123", total=99.95)
```

Returns a `structlog.stdlib.BoundLogger` wrapping the stdlib logger of the given name.

#### Event dicts in log records

The `LogRecord` of a `get_logger()` event holds the event dict in `record.msg`, so a `caplog` test reads `record.msg["event"]`. The formatter on Protean's handlers writes the event's fields at the top level of a JSON line. Other handlers differ:

- **A `dict_config` handler with a plain `logging.Formatter`**: The line holds the event dict's `repr`. The format can name a field that a logging filter writes, as in `%(trace_id)s`. To write the event's fields one by one, give the handler a `structlog.stdlib.ProcessorFormatter` with a renderer.
- **A `dict_config` handler with a `structlog.stdlib.ProcessorFormatter`**: A field that a logging filter writes, such as `trace_id`, is missing from the line, unless the formatter runs `structlog.stdlib.ExtraAdder`. Pass `extra_processors=[protean_otel_processor]` to `configure_logging()` to add the trace ids.
- **A stock `QueueHandler` that code attaches in front of Protean's handlers**: The queue carries rendered text, so the event's fields are inside the line's `event` string. Override `prepare()` to return a copy of the record that keeps the event dict in `record.msg`.
- **A stock `QueueHandler` that a `dict_config` declares**: With no formatter, `prepare()` or `format()` of its own, it keeps the event dict in `record.msg` and does not set `record.message`. In an `enqueue()` override or a handler behind the queue, call `record.getMessage()` to get the text.

### `bind_event_context` / `unbind_event_context`

```
from protean.utils.logging import bind_event_context, unbind_event_context

bind_event_context(user_id="u-42", plan="premium")
unbind_event_context("plan")
```

Adds or removes business-specific fields on the **current wide event**. Uses `structlog.contextvars`, which uses Python's `contextvars`. Each thread has its own bindings, and a new asyncio task starts with a copy of the bindings of the code that creates it.

The `access_log_handler` context manager snapshots outer bindings at handler entry, clears them for a clean handler scope, and restores them on exit. Before it emits the wide event, `access_log_handler` strips fields that collide with framework-reserved names or stdlib `LogRecord` attributes, to protect the logging contract.

Framework-reserved names that cannot be overwritten by application context:

```
kind, message_type, message_id, aggregate, aggregate_id,
events_raised, events_raised_count, repo_operations, uow_outcome,
handler, duration_ms, status, error_type, error_message,
correlation_id, causation_id
```

### `add_context` / `clear_context`

```
from protean.utils.logging import add_context, clear_context

add_context(request_id="req-abc", tenant_id="tenant-42")
logger.info("checkout_started")  # carries request_id and tenant_id
clear_context()
```

Binds request-scoped context to every subsequent log record (not just wide events). Uses the same `structlog.contextvars` store as `bind_event_context`.

### `log_method_call`

```
from protean.utils.logging import log_method_call


class PlaceOrderHandler:
    @log_method_call
    def handle(self, command): ...
```

Logs `method_call_start` / `method_call_end` / `method_call_error` at DEBUG. Arguments and keyword arguments are included on the event dict and pass through the configured redaction filter.

### `configure_for_testing`

```
from protean.utils.logging import configure_for_testing

configure_for_testing()
```

Sets the root logger to WARNING and removes any `FileHandler` attached to the root logger. Call it in `conftest.py` to keep INFO and DEBUG log lines out of your test output.

______________________________________________________________________

## Framework logger catalog

Every logger below is a stdlib `logging.Logger`. Events flow through the same `ProcessorFormatter` pipeline as `get_logger()` calls, so JSON output and console output share a single rendering pass.

Field types in each subsection describe the values emitted via the `extra` dict. Every record also carries `correlation_id`, `causation_id`, and (when `telemetry.enabled = true`) `trace_id`, `span_id`, `trace_flags`.

### `protean.access`

Level: INFO on success, WARNING on `status="slow"`, ERROR on `status="failed"`.

Under the default [`scope`](#loggingaccess), one wide event per run of a command handler, event handler, query handler or projector method.

#### `access.handler_completed`

Emitted once per successful or slow handler execution. With [`[logging.access] scope = "server"`](#loggingaccess), a successful run that is not slow emits it only in the engine, which `protean server` runs, or in an HTTP request through `DomainContextMiddleware`.

| Field                  | Type                           | Notes                                                                                                                                                                                                                                                               |
| ---------------------- | ------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `kind`                 | \`"command"                    | "event"                                                                                                                                                                                                                                                             |
| `message_type`         | `str`                          | e.g. `"Orders.PlaceOrder.v1"`. Uses `__type__` when set, else `__class__.__name__`.                                                                                                                                                                                 |
| `message_id`           | `str`                          | Message envelope id; `""` when the message has no envelope headers.                                                                                                                                                                                                 |
| `aggregate`            | `str`                          | Aggregate class name; `""` for handlers without a `part_of`.                                                                                                                                                                                                        |
| `aggregate_id`         | `str`                          | Extracted from the message stream when deducible; `""` otherwise.                                                                                                                                                                                                   |
| `events_raised`        | `list[str]`                    | Event class names raised during the handler.                                                                                                                                                                                                                        |
| `events_raised_count`  | `int`                          | `len(events_raised)`.                                                                                                                                                                                                                                               |
| `repo_operations`      | `{"loads": int, "saves": int}` | Repository load / save counts.                                                                                                                                                                                                                                      |
| `uow_outcome`          | \`"committed"                  | "rolled_back"                                                                                                                                                                                                                                                       |
| `handler`              | `str`                          | `"ClassName.method"`.                                                                                                                                                                                                                                               |
| `duration_ms`          | `float`                        | Handler duration, rounded to 2 decimals.                                                                                                                                                                                                                            |
| `status`               | \`"ok"                         | "slow"                                                                                                                                                                                                                                                              |
| `error_type`           | \`str                          | None\`                                                                                                                                                                                                                                                              |
| `error_message`        | \`str                          | None\`                                                                                                                                                                                                                                                              |
| `request_id`           | `str`                          | The `request_id` of the HTTP request in progress, as on [`protean.access.http`](#proteanaccesshttp). Present only when the handler runs in the domain context that `DomainContextMiddleware` opened. A `request_id` that the application bound for this event wins. |
| **Application fields** | any                            | Everything passed to `bind_event_context()` in the handler.                                                                                                                                                                                                         |

#### `access.handler_failed`

Emitted once per failing handler execution, at ERROR with `exc_info` set so the traceback is preserved in the rendered output.

Same fields as `access.handler_completed`, plus:

| Field           | Type  | Notes                                   |
| --------------- | ----- | --------------------------------------- |
| `error_type`    | `str` | Exception class name.                   |
| `error_message` | `str` | `str(exc)` truncated to 256 characters. |

#### Sample rendered output

A successful `PlaceOrder` command under `PROTEAN_ENV=production` (JSON renderer):

```
{
  "event": "access.handler_completed",
  "level": "info",
  "logger": "protean.access",
  "timestamp": "2026-04-23T10:15:32.418912Z",
  "kind": "command",
  "message_type": "Orders.PlaceOrder.v1",
  "message_id": "7a2b4f...",
  "aggregate": "Order",
  "aggregate_id": "ord-9b1c...",
  "events_raised": ["OrderPlaced"],
  "events_raised_count": 1,
  "repo_operations": {"loads": 0, "saves": 1},
  "uow_outcome": "committed",
  "handler": "PlaceOrderHandler.handle_place_order",
  "duration_ms": 14.27,
  "status": "ok",
  "error_type": null,
  "error_message": null,
  "correlation_id": "req-abc-123",
  "causation_id": "",
  "user_tier": "premium",
  "order_total": 99.95
}
```

`user_tier` and `order_total` come from a `bind_event_context()` call inside the handler. A failed handler raises the level to `error`, sets `status="failed"`, populates `error_type` / `error_message`, and inlines the exception traceback under the `exception` key.

______________________________________________________________________

### `protean.access.http`

Level: INFO on 2xx/3xx, WARNING on 4xx, ERROR on 5xx and unhandled exceptions.

One wide event per HTTP request processed by [`DomainContextMiddleware`](https://docs.proteanhq.com/dev/guides/fastapi/http-wide-events/index.md). Nested under `protean.access`. `Domain.configure_logging` attaches the tail sampling filter to this logger as well as to `protean.access`.

#### `access.http_completed`

Emitted on responses with status `< 500`.

| Field                       | Type             | Notes                                                                                                                                                                                       |
| --------------------------- | ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `http_method`               | `str`            | HTTP method (`GET`, `POST`, …).                                                                                                                                                             |
| `http_path`                 | `str`            | Requested URL path, query string excluded.                                                                                                                                                  |
| `http_status`               | `int`            | Response status code.                                                                                                                                                                       |
| `http_duration_ms`          | `float`          | Time from request entry to the start of the response, rounded to 2 decimals. The time spent streaming a body is not included.                                                               |
| `status`                    | `str`            | `"slow"` when `http_duration_ms > slow_handler_threshold_ms` and the threshold is above `0`, in place of a `status` your app bound. On any other request, Protean sets no `status`.         |
| `route_name`                | `str`            | FastAPI route name, `""` when no route matched.                                                                                                                                             |
| `route_pattern`             | `str`            | FastAPI route pattern (e.g. `"/orders/{id}"`).                                                                                                                                              |
| `request_id`                | `str`            | Value of the incoming `X-Request-ID` header or an auto-generated hex (max 200 chars).                                                                                                       |
| `correlation_id`            | `str`            | The correlation ID in the `X-Correlation-ID` response header: the ID the last command used, or else the request header's ID or an auto-generated one. Empty when no domain context.         |
| `commands_dispatched`       | `list[str]`      | Type names of commands processed by `domain.process()` during the request, in dispatch order.                                                                                               |
| `commands_dispatched_count` | `int`            | `len(commands_dispatched)`.                                                                                                                                                                 |
| `client_ip`                 | `str`            | First hop of `X-Forwarded-For`, else direct peer, else `""`.                                                                                                                                |
| `user_agent`                | `str`            | `User-Agent` header, truncated to 256 characters.                                                                                                                                           |
| `http_request_headers`      | \`dict[str, str] | None\`                                                                                                                                                                                      |
| `http_response_headers`     | \`dict[str, str] | None\`                                                                                                                                                                                      |
| **Application fields**      | any              | Everything bound via `bind_event_context()` inside the endpoint; see [Two layers of wide events](https://docs.proteanhq.com/dev/concepts/observability/logging/#two-layers-of-wide-events). |

#### `access.http_failed`

Emitted on responses with status `>= 500` and on unhandled endpoint exceptions. Same fields as `access.http_completed`, plus `error_type` and `error_message` when an exception was raised (and `exc_info` carrying the traceback). Protean sets no `status` on this event, however long the request ran. The middleware always echoes `X-Request-ID` on the response (including on synthesised 500s), so operators can use it to find a failed HTTP request's records in the log aggregator.

When no `access.http_failed` event records an unhandled exception, the middleware logs `Unhandled error in <METHOD> <path>` at ERROR level, with the traceback, on the `protean.integrations.fastapi.middleware` logger. That happens when `[logging.http].enabled = false`, when the path is in `exclude_paths`, or when writing the wide event fails.

______________________________________________________________________

### `protean.perf`

Level: WARNING. Holds slow-handler alerts so operators can route them independently from the success log.

#### `slow_handler`

Emitted immediately after `access.handler_completed` with `status="slow"`. Same field set as the wide event.

______________________________________________________________________

### `protean.security`

Level: WARNING. A dedicated channel for invariant, validation, and authorization failures that cross a domain boundary. Route this logger to a SIEM or alerting pipeline without sampling or format changes interfering. It is deliberately narrow so operators can trust that every entry merits attention.

#### `log_security_event`

```
from protean.integrations.logging import (
    SECURITY_EVENT_INVARIANT_FAILED,
    log_security_event,
)

log_security_event(
    SECURITY_EVENT_INVARIANT_FAILED,
    aggregate="Order",
    aggregate_id="ord-9b1c",
    invariant="total_must_equal_sum_of_items",
)
```

Signature: `log_security_event(event_type: str, **fields: Any) -> None`. Emits a WARNING on `protean.security`. The framework fills in `correlation_id` and `causation_id` from the active domain context; the caller supplies domain-specific fields. Keys that collide with stdlib `LogRecord` attributes are silently dropped.

Protean exports the four event-type constants, so call sites and operator queries use the same spelling:

```
from protean.integrations.logging import (
    SECURITY_EVENT_INVALID_OPERATION,  # "invalid_operation"
    SECURITY_EVENT_INVALID_STATE,  # "invalid_state"
    SECURITY_EVENT_INVARIANT_FAILED,  # "invariant_failed"
    SECURITY_EVENT_VALIDATION_FAILED,  # "validation_failed"
)
```

| Event name          | Emitted for                                                                                |
| ------------------- | ------------------------------------------------------------------------------------------ |
| `invariant_failed`  | Aggregate invariant violation reaching a domain boundary.                                  |
| `validation_failed` | `ValidationError` raised while dispatching a command through the API or a command handler. |
| `invalid_operation` | `InvalidOperationError` raised from a domain method.                                       |
| `invalid_state`     | `InvalidStateError` raised from a domain method.                                           |

Every emission carries these common fields:

| Field            | Type  | Notes                              |
| ---------------- | ----- | ---------------------------------- |
| `correlation_id` | `str` | Auto-injected from active context. |
| `causation_id`   | `str` | Auto-injected from active context. |
| `aggregate`      | `str` | Set by the caller when relevant.   |
| `aggregate_id`   | `str` | Set by the caller when relevant.   |
| `invariant`      | `str` | On `invariant_failed`.             |

Additional caller-supplied fields pass through, except keys colliding with stdlib `LogRecord` attributes which are silently dropped.

______________________________________________________________________

### `protean.snapshot`

Level: WARNING. A dedicated channel for snapshot lifecycle signals an operator may want to act on, such as a snapshot discarded because it predates the current aggregate schema.

#### `snapshot_discarded`

Emitted when a stored snapshot no longer constructs against the current aggregate schema, so the load path rebuilds the aggregate from its event stream. The load raises `ValidationError` when the rebuilt aggregate [fails its checks](https://docs.proteanhq.com/dev/guides/change-state/snapshots/#aggregates-that-fail-their-checks). For an aggregate that passes its checks, rebuild the snapshot with `protean snapshot create`. The command writes no snapshot for an aggregate that fails them. On a stream that [`protean eventstore prune`](https://docs.proteanhq.com/dev/reference/cli/data/eventstore/#protean-eventstore-prune) has trimmed, the load raises `ObjectNotFoundError` instead.

| Field            | Type  | Notes                                                                        |
| ---------------- | ----- | ---------------------------------------------------------------------------- |
| `aggregate`      | `str` | Aggregate class name.                                                        |
| `aggregate_id`   | `str` | Identifier of the aggregate whose snapshot was discarded.                    |
| `reason`         | `str` | The `ValidationError` message explaining why the snapshot did not construct. |
| `correlation_id` | `str` | Auto-injected from active context.                                           |
| `causation_id`   | `str` | Auto-injected from active context.                                           |

#### `log_snapshot_event`

```
from protean.integrations.logging import (
    SNAPSHOT_EVENT_DISCARDED,
    log_snapshot_event,
)

log_snapshot_event(
    SNAPSHOT_EVENT_DISCARDED,
    aggregate="User",
    aggregate_id="user-1",
    reason="extra fields not permitted",
)
```

Signature: `log_snapshot_event(event_type: str, **fields: Any) -> None`. Emits a WARNING on `protean.snapshot`, filling `correlation_id` and `causation_id` from the active domain context. Keys that collide with stdlib `LogRecord` attributes are silently dropped.

______________________________________________________________________

### `protean.server.engine`

Engine lifecycle events. DEBUG-level events appear only when the root logger is set to DEBUG. The other events are visible when the root logger is at INFO.

| Event                                       | Level       | Fields                    |
| ------------------------------------------- | ----------- | ------------------------- |
| `engine.starting`                           | DEBUG       |                           |
| `engine.subscription_started`               | INFO        | `subscription`            |
| `engine.broker_subscription_started`        | INFO        | `subscription`            |
| `engine.outbox_processor_started`           | INFO        | `processor`               |
| `engine.dlq_maintenance_started`            | INFO        |                           |
| `engine.draining_tasks`                     | DEBUG       | `count`                   |
| `engine.shutting_down`                      | INFO        |                           |
| `engine.subscriptions_stopped`              | INFO        |                           |
| `engine.stopped`                            | INFO        |                           |
| `engine.no_subscriptions`                   | WARNING     |                           |
| `engine.outbox_disabled`                    | DEBUG       |                           |
| `engine.outbox_initializing`                | DEBUG       |                           |
| `engine.creating_outbox_processor`          | DEBUG       | `processor`               |
| `engine.creating_external_outbox_processor` | DEBUG       | `processor`               |
| `engine.dlq_maintenance_init_skipped`       | ERROR (exc) |                           |
| `engine.outbox_rows_without_processor`      | WARNING     | `provider`, `unpublished` |
| `engine.outbox_leftover_probe_failed`       | WARNING     | `provider`                |
| `engine.error_handler_failed`               | ERROR (exc) |                           |
| `engine.cleanup_failed`                     | ERROR (exc) |                           |

`engine.outbox_rows_without_processor` names a provider that has unpublished outbox rows and no outbox processor. `engine.outbox_leftover_probe_failed` names a provider for which that check failed.

______________________________________________________________________

### `protean.server.subscription`

Lifecycle and error events for the per-subscriber processing loop.

| Event                    | Level       | Fields                  |
| ------------------------ | ----------- | ----------------------- |
| `subscription.started`   | INFO        | `subscriber`            |
| `subscription.cancelled` | INFO        | `subscriber`            |
| `subscription.shutdown`  | INFO        | `subscriber`            |
| `subscription.error`     | ERROR (exc) | `subscriber`, `attempt` |

Per-message handler timing and completion go to the dedicated `protean.access` logger (see above). They do not appear on this logger.

______________________________________________________________________

### `protean.server.outbox_processor`

Outbox lifecycle, batch publishing and the outcome of each message. The engine also emits each publish outcome as a trace event (`outbox.published`, `outbox.failed`, and their `outbox.external_*` forms).

| Event                            | Level       | Fields                                         |
| -------------------------------- | ----------- | ---------------------------------------------- |
| `outbox.initializing`            | DEBUG       | `database_provider`, `broker_provider`         |
| `outbox.broker_selected`         | DEBUG       | `broker`                                       |
| `outbox.repo_selected`           | DEBUG       | `repo`                                         |
| `outbox.initialized`             | DEBUG       | `database_provider`, `broker_provider`         |
| `outbox.batch_fetched`           | DEBUG       | `count`                                        |
| `outbox.batch_completed`         | INFO        | `total`, `successful`, `failed`, `released`    |
| `outbox.message_already_claimed` | WARNING     | `message_id`                                   |
| `outbox.message_published`       | DEBUG       | `stream`, `message_id` (first 8 characters)    |
| `outbox.publish_failed`          | WARNING     | `message_id`, `error_type`, `error`            |
| `outbox.processing_error`        | ERROR (exc) | `message_id`                                   |
| `outbox.status_save_failed`      | ERROR (exc) | `message_id`                                   |
| `outbox.broker_published`        | DEBUG       | `message_id`, `broker_message_id`              |
| `outbox.broker_publish_failed`   | ERROR (exc) | `message_id`                                   |
| `outbox.release_failed`          | ERROR (exc) | `message_id`                                   |
| `outbox.cleanup`                 | DEBUG       | `database_provider`, `broker_provider`         |
| `outbox.cleanup_completed`       | INFO        | `total`, `published`, `abandoned`, `discarded` |
| `outbox.cleanup_failed`          | ERROR (exc) |                                                |

When another worker claims a row between this worker's read and its save, the version-checked save raises `ExpectedVersionError`. The processor logs `outbox.message_already_claimed` for it, as for any refused write. The save failure is also logged on other loggers first: `uow.commit_failed` on `protean.core.unit_of_work` when the conflict surfaces at commit, or "Failed saving entity because ..." at ERROR on `protean.infra.dao` when it surfaces at the save.

______________________________________________________________________

### `protean.core.unit_of_work`

Transaction-boundary events. DEBUG covers the happy path; commit/rollback failures use `logger.exception(...)` so stack traces are preserved.

| Event                               | Level       | Fields        |
| ----------------------------------- | ----------- | ------------- |
| `uow.committing`                    | DEBUG       | `uow_id`      |
| `uow.commit_successful`             | DEBUG       |               |
| `uow.commit_failed`                 | ERROR (exc) |               |
| `uow.rollback_successful`           | DEBUG       |               |
| `uow.rollback_failed`               | ERROR (exc) |               |
| `uow.queued_commands_lost`          | ERROR (exc) | `command_ids` |
| `uow.after_commit_callback_failed`  | ERROR (exc) |               |
| `uow.after_publish_callback_failed` | ERROR (exc) |               |

`uow.queued_commands_lost` names the asynchronous commands whose outbox rows could not be saved after the transaction committed. The server does not run these commands. Submit them again. The `protean.domain.command_processor` logger writes the same event when the Unit of Work belongs to another domain.

Protean writes `uow.after_commit_callback_failed` or `uow.after_publish_callback_failed` when a callback that runs after the commit raises. The commit still returns normally.

______________________________________________________________________

### `protean.domain.registry`

The registry logs a "Replacing Element" message when a class replaces a different class with the same fully qualified name.

| Replacement                    | Level   |
| ------------------------------ | ------- |
| Protean generated both classes | DEBUG   |
| Any other replacement          | WARNING |

Protean generates the outbox and `ProcessedMessage` classes, fact events and process manager transition events. A second `domain.init()` can generate them again.

### `protean.domain.infrastructure`

Level: WARNING. `domain.init()` logs a message that names both databases when two managed databases generate the same class name.

Protean generates outbox classes for each managed database when the outbox is on. It generates `ProcessedMessage` classes for each one when a projector or subscriber sets `idempotent=True`. The class name starts with the database name in CamelCase, so `my_db` and `MyDb` both generate `MyDbOutbox`. The registry keeps only the class of the database that the message names last.

______________________________________________________________________

### `protean.adapters.broker.redis`

Failures on the Redis broker adapter. Most events are emitted via `logger.exception(...)` so the traceback is preserved. The structured event name also serves as the query key.

| Event                               | Level       |
| ----------------------------------- | ----------- |
| `broker.redis.connection_exhausted` | ERROR       |
| `broker.redis.reconnect_failed`     | ERROR (exc) |
| `broker.redis.read_failed`          | ERROR (exc) |
| `broker.redis.read_blocking_failed` | ERROR (exc) |
| `broker.redis.get_next_failed`      | ERROR (exc) |
| `broker.redis.ack_failed`           | ERROR (exc) |
| `broker.redis.nack_failed`          | ERROR (exc) |
| `broker.redis.nogroup_retry_failed` | ERROR (exc) |
| `broker.redis.deserialize_failed`   | ERROR (exc) |
| `broker.redis.health_check_failed`  | ERROR (exc) |
| `broker.redis.info_failed`          | ERROR (exc) |
| `broker.redis.data_reset_failed`    | ERROR (exc) |

`broker.redis.connection_exhausted` carries `max_attempts`; the other events rely on the traceback rather than per-record `extra` fields.

### `protean.adapters.broker.inline`

| Event                                 | Level       |
| ------------------------------------- | ----------- |
| `broker.inline.ack_failed`            | ERROR (exc) |
| `broker.inline.ack_log_failed`        | ERROR (exc) |
| `broker.inline.nack_failed`           | ERROR (exc) |
| `broker.inline.nack_retry_failed`     | ERROR (exc) |
| `broker.inline.nack_log_failed`       | ERROR (exc) |
| `broker.inline.nack_handle_failed`    | ERROR (exc) |
| `broker.inline.max_retries_failed`    | ERROR (exc) |
| `broker.inline.requeue_failed`        | ERROR (exc) |
| `broker.inline.timeout_log_failed`    | ERROR (exc) |
| `broker.inline.dlq_replay_log_failed` | ERROR (exc) |

A `*_log_failed` event reports a log call that raised. The broker then carries on as if the log call had succeeded.

### `protean.adapters.broker.redis_pubsub`

| Event                                     | Level       |
| ----------------------------------------- | ----------- |
| `broker.redis_pubsub.health_check_failed` | WARNING     |
| `broker.redis_pubsub.data_reset_failed`   | ERROR (exc) |

______________________________________________________________________

### `protean.adapters.database.sqlalchemy`

Level: WARNING. The adapter installs SQLAlchemy engine listeners at provider construction time.

#### `repository.sqlalchemy.slow_query`

Emitted on the `protean.adapters.database.sqlalchemy.slow_query` child logger whenever a query's duration exceeds `slow_query_threshold_ms`.

| Field          | Type    | Notes                                                                                 |
| -------------- | ------- | ------------------------------------------------------------------------------------- |
| `statement`    | `str`   | SQL statement, truncated to `slow_query_truncate_chars` with trailing `...` when cut. |
| `parameters`   | `Any`   | Bound parameters. Pass through the redaction filter.                                  |
| `duration_ms`  | `float` | Measured from `before_cursor_execute` to `after_cursor_execute`.                      |
| `threshold_ms` | `float` | Effective threshold at emission.                                                      |

#### `repository.sqlalchemy.query`

Emitted on the sibling `protean.adapters.database.sqlalchemy.query` logger at DEBUG for every query. Off by default, enable by setting its level to `DEBUG` in `[logging.per_logger]`.

Same field set as `slow_query`, minus `threshold_ms`.

______________________________________________________________________

### `protean.adapters.database.elasticsearch`

Level: WARNING. Index lifecycle and query failures. Event names follow `repository.elasticsearch.<event>`.

______________________________________________________________________

## Trace-context fields

When `telemetry.enabled = true` in `domain.toml`, `Domain.configure_logging()` attaches `OTelTraceContextFilter` to the root stdlib logger and to each of its handlers. It also adds `protean_otel_processor` to the structlog pipeline. Every log record receives:

| Field         | Type  | Notes                                  |
| ------------- | ----- | -------------------------------------- |
| `trace_id`    | `str` | 32-char hex; `""` when no active span. |
| `span_id`     | `str` | 16-char hex; `""` when no active span. |
| `trace_flags` | `int` | `0` or `1`; `0` when no active span.   |

The helpers are lazy. When `opentelemetry` is not installed they return `("", "", 0)` and cache that decision, so telemetry-disabled deployments pay no per-record cost.

______________________________________________________________________

## Correlation fields

Always present on every record when auto-configuration is active:

| Field            | Type  | Notes                                                                                                                            |
| ---------------- | ----- | -------------------------------------------------------------------------------------------------------------------------------- |
| `correlation_id` | `str` | From `g.message_in_context.metadata.domain.correlation_id`, falling back to `g.correlation_id`. `""` outside any domain context. |
| `causation_id`   | `str` | Same extraction path, falling back to `g.causation_id`.                                                                          |

Protean overwrites a `correlation_id` or `causation_id` that a call passes through `extra=`. Outside a domain context it sets both to `""`. To supply your own values, set `g.correlation_id` and `g.causation_id`.

See [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md) for how IDs propagate across HTTP headers, OTel spans, events, and CLI commands.

______________________________________________________________________

## Redaction

Values whose keys match the configured list are replaced with the literal string `[REDACTED]`. Matching is case-insensitive. Nested `dict`, `list`, and `tuple` values are scanned up to **5 levels deep**; deeper nesting is left untouched.

### Default redact keys

```
password, token, secret, api_key, authorization, cookie, session, csrf
```

The `[logging].redact` list is **unioned** with these defaults. Operators cannot disable a core protection by supplying their own list, even an empty one, or `redact = false`. `protean.utils.logging.configure_logging()` adds no redaction when you call it without `redact`.

To turn redaction off in your own process, call `domain.configure_logging(redact=None)` before `domain.init()`. Commands that apply `[logging]`, such as `protean server`, still mask the default keys.

### Extending the list

```
[logging]
redact = ["x-internal-token", "customer_ssn"]
```

### Where redaction runs

- **structlog pipeline:** the processor returned by `make_redaction_processor()` is appended to `extra_processors` so it runs **last**, after every caller-supplied processor.
- **stdlib pipeline:** when a redact list is configured, `ProteanRedactionFilter` is attached to the root logger and to each of its handlers. It runs after Protean's correlation and trace-context filters, so `correlation_id`, `causation_id`, `trace_id` and `span_id` are masked when the redact list names them.
- **Behind a `QueueHandler`:** a `ProteanRedactionFilter` on a handler that a `QueueListener` feeds masks `get_logger()` events when the `dict_config` declares a stock `logging.handlers.QueueHandler` without a formatter. The `QueueHandler` queues a copy of the event dict. The copy keeps `None`, `str`, `int`, `float`, `bool`, `bytes`, `dict`, `list` and `tuple` values, and turns an instance of a subclass into the base type. A value of any other type arrives as its `repr()`, and so does a `dict`, `list` or `tuple` nested 10 levels below the event dict. A `dict` key arrives as its `repr()` unless it is `None`, a `str`, an `int`, a `float` or a `bool`. When the containers in a field form a reference cycle, the copy holds each non-empty `dict`, `list` or `tuple` in that field once. A repeat arrives as `{...}`, `[...]` or `(...)`, and so does a non-empty container at the 10-level limit. A `QueueHandler` with its own formatter queues text and needs the filter on the `QueueHandler` itself. A `QueueHandler` whose own `prepare()` or `format()` produces the queued text needs the filter there too. A filter that the `dict_config` declares on the root logger also works when the `QueueHandler` is a root handler, because `configure_logging()` copies the filter to each root handler.
- **`log_method_call`:** inherits redaction transparently because it routes through the same pipeline.

See the [concept page](https://docs.proteanhq.com/dev/concepts/observability/logging/#why-redaction-is-processor-based) for why redaction runs as a pipeline stage rather than at call sites.

______________________________________________________________________

## Multi-worker logging

`protean server --workers N` (with `N > 1`) installs a `logging.handlers.QueueHandler` as the sole root handler for each worker. On the supervisor, it installs a `logging.handlers.QueueListener` that drains the queue and forwards records to the supervisor's configured handlers.

The listener is stopped in a `finally` block on shutdown so buffered records are flushed before the supervisor exits. Single-worker mode is unchanged, no queue overhead.

See [`protean.server.supervisor`](https://docs.proteanhq.com/dev/reference/server/supervisor/index.md) for supervisor configuration, and the [concept page](https://docs.proteanhq.com/dev/concepts/observability/logging/#multi-worker-hygiene) for the rationale.
