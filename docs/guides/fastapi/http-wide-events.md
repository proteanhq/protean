# HTTP wide events

!!! abstract "What is a wide event?"
    A **wide event** is one rich, structured log line per unit of work (a
    handled message, an HTTP request) that carries every field an operator
    might want to query on. It replaces a stream of thin events that you later
    have to join by correlation ID. The pattern comes from Boris Tane's
    [*Logging Sucks*](https://loggingsucks.com) and Stripe's
    [canonical log lines](https://brandur.org/canonical-log-lines).
    See the [logging concept page](../../concepts/observability/logging.md#the-wide-event-pattern)
    for the full rationale.

`DomainContextMiddleware` emits one **wide event per HTTP request** on
the `protean.access.http` logger. The event carries the request envelope
(method, path, status, duration), the commands dispatched during the
request, a `request_id`, and a `correlation_id` that links the HTTP layer
to the domain-layer [`protean.access`](../server/logging.md) events
produced by the handler mixin.

Here is how to wire it up, configure it, and enrich what it records. For the
full
field schema see the [logging reference](../../reference/logging.md#proteanaccesshttp);
for the design rationale behind the two-layer split see the
[logging concepts page](../../concepts/observability/logging.md#two-layers-of-wide-events).

---

## What you get by default

As soon as you install `DomainContextMiddleware`, every HTTP request
produces a wide event like this (production JSON renderer):

```json
{
  "event": "access.http_completed",
  "level": "info",
  "logger": "protean.access.http",
  "timestamp": "2026-04-23T10:15:32.401Z",
  "http_method": "POST",
  "http_path": "/orders",
  "http_status": 201,
  "http_duration_ms": 18.92,
  "route_name": "place_order",
  "route_pattern": "/orders",
  "request_id": "req-7a2b4f",
  "correlation_id": "req-abc-123",
  "commands_dispatched": ["PlaceOrder"],
  "commands_dispatched_count": 1,
  "client_ip": "203.0.113.42",
  "user_agent": "MyApp/2.3 (iOS 17.2)"
}
```

The HTTP wide event's log level matches the response severity: INFO for
2xx/3xx, WARNING for 4xx, and ERROR for 5xx or unhandled exceptions. A 5xx
event carries `error_type` and `error_message` plus the inlined traceback under
`exception`.

An unhandled exception is still logged when no wide event records it. That
happens when `enabled = false`, when the path is in `exclude_paths`, or when
writing the wide event fails. The middleware then logs
`Unhandled error in <METHOD> <path>` at ERROR level, with the traceback, on the
`protean.integrations.fastapi.middleware` logger.

---

## Enable it

`DomainContextMiddleware` emits HTTP wide events by default. They appear once
logging is configured, which `domain.init()` does on its own:

```python
--8<-- "guides/fastapi/http-wide-events/001/domain.py:enable-imports"
--8<-- "guides/fastapi/http-wide-events/001/domain.py:enable"
```

```python
--8<-- "guides/fastapi/http-wide-events/001/domain.py:enable-catalogue"
```

```python
# fragment
--8<-- "guides/fastapi/http-wide-events/001/domain.py:enable-app"
```

No other wiring is required. The logger name (`protean.access.http`) is
pre-configured at INFO by `Domain.configure_logging()`.

---

## Tune via `domain.toml`

```toml
[logging.http]
enabled = true
exclude_paths = ["/healthz", "/readyz", "/metrics"]
log_request_headers = false
log_response_headers = false
```

The [reference](../../reference/logging.md#logginghttp) gives the type, the
default and the effect of each key.

### Override per-middleware

Explicit constructor arguments on `DomainContextMiddleware` override the
domain config for that middleware instance:

```python
# fragment
--8<-- "guides/fastapi/http-wide-events/002/domain.py:domain"
--8<-- "guides/fastapi/http-wide-events/002/domain.py:override"
```

Passing `None` (the default) defers to `[logging.http]`. An explicit
`True`/`False` or list that you pass overrides the config.

---

## Enrich with business context

Use the same `bind_event_context()` API as domain handlers. Bindings made
inside a FastAPI endpoint are added to both the HTTP wide event *and* any
domain wide events emitted by commands dispatched during the request:

```python
--8<-- "guides/fastapi/http-wide-events/003/domain.py:imports"
--8<-- "guides/fastapi/http-wide-events/003/domain.py:elements"
--8<-- "guides/fastapi/http-wide-events/003/domain.py:context"
--8<-- "guides/fastapi/http-wide-events/003/domain.py:endpoint"
```

The resulting `access.http_completed` event now carries `user_id`,
`user_tier`, and `device_platform` alongside the framework fields. So
does the `access.handler_completed` event emitted by `PlaceOrderHandler`.

### Framework fields are protected

Keys that collide with framework-reserved HTTP fields (`http_method`,
`http_status`, `request_id`, etc.) or stdlib `LogRecord` attributes are dropped
before emission. Application code cannot accidentally (or intentionally)
overwrite `http_status=200` with a value of its own. See the [concept
page](../../concepts/observability/logging.md#how-protean-builds-wide-events-automatically)
for why.

---

## Correlate HTTP and domain events

Every HTTP response echoes `X-Request-ID` back to the caller, even a 500 response that Protean generates for an unhandled exception.
Query your log aggregator by that value to get every wide event of a single
request:

```logql
{logger=~"protean.access.*"}
  | json
  | request_id="req-7a2b4f"
```

One HTTP event plus every domain event emitted during the same request, in the
domain context that the middleware opened. A handler that the Protean server runs
later belongs to no request, so its event has no `request_id`. When a command of
the request raised the event it handles, query by that command's
`correlation_id` to find it. A domain event that includes a `request_id` bound by
your code keeps your value.

The HTTP event's `correlation_id` is the value of the `X-Correlation-ID` response
header.

If your incoming client already sends `X-Request-ID`, the middleware
reuses it (truncated to 200 characters for safety); otherwise it
generates a hex UUID.

For multi-service setups, pass through `X-Correlation-ID` as well: the
middleware extracts it first, falling back to `X-Request-ID`. See
[Correlation and Causation IDs](../observability/correlation-and-causation.md)
for how the IDs propagate across services.

---

## Combine with tail sampling

HTTP requests can have much higher volume than domain operations
(scanners, health checks, bots). `Domain.configure_logging` applies the
[tail sampling config](../server/logging.md#control-wide-event-volume-with-tail-sampling)
to the `protean.access.http` logger as well as to `protean.access`. Three rules
can keep an HTTP wide event whatever the `default_rate`:

- **Error rule**: with `always_keep_errors` on, it keeps every 5xx and unhandled
  exception.
- **Slow rule**: with `always_keep_slow` on, it keeps every event with
  `status = "slow"`. Protean sets that value when a request takes longer than
  [`slow_handler_threshold_ms`](../../reference/logging.md#logging-config-section)
  to start a response with a status below 500. A threshold of `0` turns this off.
- **Critical-stream rule**: it matches only when your app binds a `message_type`.
  On a path that maps to a domain, bind it with `bind_event_context()` in the
  endpoint. On any path, you can bind it with `add_context()` in an outer
  middleware. Protean sets no `message_type` on an HTTP wide event.

`default_rate` samples the rest.

On a slow request, `"slow"` replaces a `status` that your app bound. On every
other request, the event keeps your value.
The error rule also matches a `status` of `"failed"` that your app binds. On a slow
request `"slow"` replaces that value too, so the error rule does not match it.

A common production shape:

```toml
[logging.sampling]
enabled = true
default_rate = 0.01          # keep 1% of happy-path requests
always_keep_errors = true    # all 5xx and unhandled exceptions
always_keep_slow = true      # every event with status="slow"
critical_streams = ["*.Payment*", "*.Auth*"]  # domain message types
```

Combined with `[logging.http].exclude_paths` for liveness probes, this config
typically cuts HTTP wide event volume by 95 %+. On the paths you do not exclude,
it still keeps every error and every slow request.

---

## See also

- **[Logging guide](../server/logging.md)**: Configuring the framework
  logger, `bind_event_context()` on domain handlers.
- **[Logging reference](../../reference/logging.md#proteanaccesshttp)**:
  full field schema for `access.http_completed` and `access.http_failed`.
- **[Logging concepts](../../concepts/observability/logging.md#two-layers-of-wide-events)**:
  why the HTTP and domain layers are separate loggers.
- **[Correlation and Causation IDs](../observability/correlation-and-causation.md)**:
  how `correlation_id` propagates across HTTP headers, commands, events,
  and log records.
- **[ADR-0010: Logging overhaul and wide event architecture](../../adr/0010-logging-overhaul-and-wide-event-architecture.md)**:
  design rationale for the two-layer split and the `bind_event_context`
  dual-write.
