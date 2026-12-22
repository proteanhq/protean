# Logging

Protean ships with structured logging that configures itself. When you call `domain.init()`, every log line from framework internals, your handler code, and the SQLAlchemy adapter goes through the same `structlog` pipeline, as JSON in production and as colored console output in development.

The tasks operators and application developers do most often are below. For the full schema of every framework event and every config key, see the [Logging reference](https://docs.proteanhq.com/dev/reference/logging/index.md). For the design rationale behind the wide event pattern, see [Logging concepts](https://docs.proteanhq.com/dev/concepts/observability/logging/index.md).

______________________________________________________________________

## Quick start

```
from protean import Domain

domain = Domain()
domain.init()  # auto-configures logging
```

That is the whole setup. `Domain.init()` auto-detects `PROTEAN_ENV`, picks a sensible level and format, and installs correlation injection so every log record is queryable by `correlation_id`. When `telemetry.enabled = true`, Protean additionally injects OpenTelemetry `trace_id`, `span_id`, and `trace_flags` so logs line up with traces in your APM tool.

The default level and format depend on the environment. Protean reads `PROTEAN_ENV`, then `ENV`, then `ENVIRONMENT`:

| Environment               | Level     | Format          |
| ------------------------- | --------- | --------------- |
| `development`             | `DEBUG`   | colored console |
| `production`, `staging`   | `INFO`    | JSON            |
| `test`                    | `WARNING` | colored console |
| unset, or any other value | `INFO`    | colored console |

With no environment variable set, a script or a REPL session logs at `INFO`, so `domain.init()` writes no `DEBUG` lines. At `INFO`, Protean holds `protean.core` and `protean.adapters` at `WARNING`, so their `INFO` lines, such as `Executing use case`, do not show either. To see the framework's `DEBUG` lines, do one of these:

- set `PROTEAN_ENV=development`
- set `PROTEAN_LOG_LEVEL=DEBUG`
- pass the global flag before the command: `protean --log-level DEBUG <command>`
- set `level = "DEBUG"` under `[logging]` in `domain.toml`

To log from application code:

```
from protean.utils.logging import get_logger

logger = get_logger(__name__)
logger.info("order_placed", order_id="ord-123", total=99.95)
```

Keyword arguments become structured fields in JSON output and colored key-value pairs in console output. Prefer keyword arguments over f-strings so values remain queryable downstream, see [why structured logs?](https://docs.proteanhq.com/dev/concepts/observability/logging/#why-structured-logs) for the rationale.

### What a wide event looks like

When a command handler runs, Protean emits one wide event on the `protean.access` logger. Under `PROTEAN_ENV=production` the renderer is JSON:

```
{
  "event": "access.handler_completed",
  "level": "info",
  "logger": "protean.access",
  "timestamp": "2026-04-23T10:15:32.418912Z",
  "kind": "command",
  "message_type": "Orders.PlaceOrder.v1",
  "aggregate": "Order",
  "aggregate_id": "ord-9b1c",
  "events_raised": ["OrderPlaced"],
  "events_raised_count": 1,
  "repo_operations": {"loads": 0, "saves": 1},
  "uow_outcome": "committed",
  "handler": "PlaceOrderHandler.handle_place_order",
  "duration_ms": 14.27,
  "status": "ok",
  "correlation_id": "req-abc-123",
  "causation_id": ""
}
```

When a handler fails, Protean sets the level to `error` and `status` to `"failed"`, and keeps the traceback:

```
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

Running under `PROTEAN_ENV=development` swaps the JSON renderer for a colored `ConsoleRenderer`, with the same fields inline as `key=value` pairs. See the [Logging reference](https://docs.proteanhq.com/dev/reference/logging/#proteanaccess) for the full field list.

______________________________________________________________________

## Configure via `domain.toml`

You configure logging declaratively in the `[logging]` section. A typical production configuration:

```
[logging]
level = "INFO"
format = "json"
log_dir = "/var/log/myapp"
redact = ["x-internal-token"]

[logging.per_logger]
"myapp.orders" = "DEBUG"
```

Every key is optional. See the [reference page](https://docs.proteanhq.com/dev/reference/logging/#logging-config-section) for the full key list, types, defaults, and precedence rules.

______________________________________________________________________

## Override from the CLI

Every `protean` command accepts three global flags that take precedence over `domain.toml`. They are defined on the top-level callback, so they must precede the subcommand:

```
protean --log-level DEBUG server
protean --log-format json server
protean --log-config ./logging.json server      # full dictConfig JSON
```

`--log-level` and `--log-format` override only the level and the format. The rest of `[logging]` still applies, so redaction, `per_logger` levels, and the correlation filter stay in place while you raise the verbosity.

`--log-config` applies the supplied JSON via `logging.config.dictConfig()`, and `server` and `observatory` then skip the domain's `[logging]` section. The correlation filter is still installed on the root logger and on each handler your `dictConfig` puts on it. Add the redaction filter to your `dictConfig` yourself if you need it. If your application adds a handler to the root logger after logging is configured, add the filters to that handler yourself. The same goes for handlers your `dictConfig` puts on named loggers, and for child loggers that set `propagate = False`: their records never reach the root logger's handlers. A later call to `protean.utils.logging.configure_logging()` without `dict_config` replaces the root handlers and leaves the new ones without the correlation filter; call `Domain.configure_logging()` again to attach it. If your `dictConfig` leaves the root logger without handlers, `Domain.init()` applies `[logging]` anyway.

The `--debug` flag on `protean server` and `protean observatory` was removed in v0.17.0. Use `protean --log-level DEBUG server` instead. The flag works the same way for multi-worker (`--workers N`) and `--reload` runs: `--log-level`, `--log-format` and `--log-config` reach every worker process, and each worker applies them the way the parent does.

______________________________________________________________________

## Override programmatically

When `domain.toml` does not fit your case (tests, one-off scripts, embedded domains), call `Domain.configure_logging()` directly. Explicit keyword arguments override `domain.toml`. `Domain.configure_logging()` still reads `PROTEAN_LOG_LEVEL` as an override for `level` unless you pass `level=`:

```
domain.configure_logging(level="DEBUG", format="json")
```

If you already called `domain.init()`, calling `configure_logging()` again replaces the handlers and re-installs the correlation filter. This is safe to do in tests to reset state.

______________________________________________________________________

## Enrich wide events with business context

Protean emits one wide event per handled command, event, query, or projector on the `protean.access` logger. The framework fills in domain context automatically; application code adds business-specific fields with `bind_event_context()`:

```
from protean import Aggregate, Command, CommandHandler, Domain
from protean.fields import Float, Identifier, String

domain = Domain(name="Orders")


class Order(Aggregate):
    customer_id: Identifier(required=True)
    total: Float(required=True)


class PlaceOrder(Command, part_of=Order):
    customer_id: Identifier(required=True)
    total: Float(required=True)
    user_tier: String(default="standard")
    coupon_code: String()


from protean import handle
from protean.utils.logging import bind_event_context


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder) -> None:
        bind_event_context(
            user_tier=command.user_tier,
            order_total=float(command.total),
            coupon_applied=command.coupon_code is not None,
        )
        # ... handler logic ...
```

The framework and application fields merge into the single wide event emitted when the handler returns. See the [reference](https://docs.proteanhq.com/dev/reference/logging/#bind_event_context-unbind_event_context) for field-reservation rules and the [concept page](https://docs.proteanhq.com/dev/concepts/observability/logging/#query-oriented-field-design) for guidance on choosing queryable dimensions.

______________________________________________________________________

## Use structured events in application code

`get_logger()` returns a structlog logger bound to the stdlib logger of the given name. Events are keyword arguments, not f-strings:

```
from protean.utils.logging import get_logger

logger = get_logger(__name__)
logger.info(
    "payment_refunded", order_id="ord-123", amount=19.99, reason="customer_request"
)
```

For context that should appear on every record inside a scope, use `add_context()`:

```
from protean.utils.logging import add_context, clear_context

add_context(request_id="abc-123", tenant_id="tenant-42")
try:
    logger.info("processing")  # includes request_id and tenant_id
    logger.info("processed")
finally:
    clear_context()
```

`add_context()` uses `contextvars`, so it propagates correctly across `await` boundaries and thread-local scope.

______________________________________________________________________

## Control wide event volume with tail sampling

By default Protean emits one wide event per handled message. At scale (millions of messages per day) this can become expensive to store and query. **Tail sampling** keeps every error and slow request (the events that actually help you debug) and samples the happy path at a configurable rate.

Enable it declaratively:

```
[logging.sampling]
enabled = true
default_rate = 0.05         # keep 5 % of happy-path events
always_keep_errors = true   # status="failed" / ERROR+ level
always_keep_slow = true     # status="slow"
critical_streams = ["*.Payment*", "*.Auth*"]   # fnmatch globs on message_type
```

Every kept event carries three metadata fields so log aggregators can compute accurate throughput from sampled data:

```
{
  "event": "access.handler_completed",
  "sampling_decision": "kept",
  "sampling_rule": "random",
  "sampling_rate": 0.05
}
```

To reconstruct the true count: `actual_count = sampled_count / sampling_rate`.

Rules apply in order; first match wins: `always_keep_errors` → `always_keep_slow` → `critical_streams` → random sampling at `default_rate`. See the [reference](https://docs.proteanhq.com/dev/reference/logging/#loggingsampling) for per-key details and the [concept page](https://docs.proteanhq.com/dev/concepts/observability/logging/#tail-sampling-keep-what-matters-at-scale) for why tail sampling beats head sampling.

Keep the safety defaults on

Setting `always_keep_errors = false` or `always_keep_slow = false` combined with a low `default_rate` will silently drop the events you most want to see. The safety defaults stop sampling from dropping errors and slow events.

______________________________________________________________________

## Emit a security event

`protean.security` is a dedicated channel for invariant, validation, and authorization failures that cross a domain boundary. Framework code emits to this channel automatically for aggregate invariant violations and the three `Invalid*` exceptions. To emit from application code:

```
from protean.integrations.logging import (
    SECURITY_EVENT_VALIDATION_FAILED,
    log_security_event,
)


def check_admin_access(user, resource):
    if not user.can_access(resource):
        log_security_event(
            SECURITY_EVENT_VALIDATION_FAILED,
            aggregate="Resource",
            aggregate_id=resource.id,
            user_id=user.id,
            reason="not_authorized",
        )
        raise PermissionDenied()
```

`correlation_id` and `causation_id` are auto-injected from the active domain context. Route this logger to your SIEM with no sampling or format filters attached so every entry is delivered intact. See the [reference](https://docs.proteanhq.com/dev/reference/logging/#proteansecurity) for the full list of framework-emitted event types.

______________________________________________________________________

## Disable auto-configuration

When Protean is embedded inside an application that already configured its own logging (Django, a custom server, an OS-level journald shim), set `PROTEAN_NO_AUTO_LOGGING=1` before calling `domain.init()`:

```
export PROTEAN_NO_AUTO_LOGGING=1
```

Single-worker `protean server` and `protean observatory` honor `PROTEAN_NO_AUTO_LOGGING` too: they keep any logging that your domain module configures on import. The worker processes of a multi-worker or `--reload` run do not read it. They apply `[logging]`, or the `--log-config` file when you pass one.

You can then wire whichever parts of Protean's integration you want manually:

```
import logging

from protean.integrations.logging import ProteanCorrelationFilter

for handler in logging.getLogger().handlers:
    handler.addFilter(ProteanCorrelationFilter())
```

Attach the correlation filter to each handler on the root logger. A filter on a logger runs only for records logged on that logger, so a filter on the root logger misses records from child loggers such as `logging.getLogger("myapp.orders")`.

`Domain.init()` also detects a pre-configured root logger (handlers already attached) and skips its auto-configuration in that case, so in many embedded setups no env var is needed.

______________________________________________________________________

## Minimize noise in tests

In `conftest.py`:

```
from protean.utils.logging import configure_for_testing

configure_for_testing()
```

This sets the root logger to WARNING and removes file handlers.

To capture a `get_logger()` event with pytest's `caplog` fixture, call `configure_logging()` in the test and then add `caplog.handler` to the root logger. `configure_logging()` replaces the root handlers, and caplog's handler is one of them. A captured `get_logger()` record holds the event dict in `record.msg`, so the test reads `record.msg["event"]` and the event's fields from that dict:

```
# fragment
configure_logging(level="INFO", format="json")
logging.getLogger().addHandler(caplog.handler)
get_logger("app.orders").info("order.placed", order_id="o-1")

[record] = [r for r in caplog.records if r.name == "app.orders"]
assert record.msg["event"] == "order.placed"
assert record.msg["order_id"] == "o-1"
```

______________________________________________________________________

## See also

- **[Logging reference](https://docs.proteanhq.com/dev/reference/logging/index.md)**: Every config key, every framework logger, every event schema. Includes the `@log_method_call` decorator for handler-method entry/exit tracing at DEBUG.
- **[Logging concepts](https://docs.proteanhq.com/dev/concepts/observability/logging/index.md)**: Wide events, query-oriented field design, backend selection, what Protean deliberately does not do.
- **[Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md)**: how `correlation_id` propagates through commands, events, HTTP headers, OTel spans, and log records.
- **[OpenTelemetry Integration](https://docs.proteanhq.com/dev/guides/server/opentelemetry/index.md)**: Distributed tracing and how `trace_id` / `span_id` reach log records.
- **[FastAPI HTTP wide events](https://docs.proteanhq.com/dev/guides/fastapi/http-wide-events/index.md)**: One wide event per HTTP request, correlated with the domain-layer access log.
- **[Production Deployment](https://docs.proteanhq.com/dev/guides/server/production-deployment/index.md)**: Container deployment, supervisor configuration, multi-worker mode (see also the [multi-worker logging](https://docs.proteanhq.com/dev/reference/logging/#multi-worker-logging) reference for the `QueueHandler` / `QueueListener` setup pattern).
