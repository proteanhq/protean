# HTTP wide events

What is a wide event?

A **wide event** is one rich, structured log line per unit of work (a handled message, an HTTP request) that carries every field an operator might want to query on. It replaces a stream of thin events that you later have to join by correlation ID. The pattern comes from Boris Tane's [*Logging Sucks*](https://loggingsucks.com) and Stripe's [canonical log lines](https://brandur.org/canonical-log-lines). See the [logging concept page](https://docs.proteanhq.com/dev/concepts/observability/logging/#the-wide-event-pattern) for the full rationale.

`DomainContextMiddleware` emits one **wide event per HTTP request** on the `protean.access.http` logger. The event carries the request envelope (method, path, status, duration), the commands dispatched during the request, a `request_id`, and a `correlation_id` that links the HTTP layer to the domain-layer [`protean.access`](https://docs.proteanhq.com/dev/guides/server/logging/index.md) events produced by the handler mixin.

Here is how to wire it up, configure it, and enrich what it records. For the full field schema see the [logging reference](https://docs.proteanhq.com/dev/reference/logging/#proteanaccesshttp); for the design rationale behind the two-layer split see the [logging concepts page](https://docs.proteanhq.com/dev/concepts/observability/logging/#two-layers-of-wide-events).

______________________________________________________________________

## What you get by default

As soon as you install `DomainContextMiddleware`, every HTTP request produces a wide event like this (production JSON renderer):

```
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

Known issue: the correlation ID is empty with Protean's own logging setup

The middleware writes the wide event after the request's domain context has closed. The correlation filter that `domain.init()` installs on the log handlers then finds no correlation ID and sets `correlation_id` to `""`. The `request_id` field is not affected. A logging setup without Protean's correlation filter keeps the ID shown above.

The HTTP wide event's log level matches the response severity: INFO for 2xx/3xx, WARNING for 4xx, and ERROR for 5xx or unhandled exceptions. A 5xx event carries `error_type` and `error_message` plus the inlined traceback under `exception`.

An unhandled exception is still logged when no wide event records it. That happens when `enabled = false`, when the path is in `exclude_paths`, or when writing the wide event fails. The middleware then logs `Unhandled error in <METHOD> <path>` at ERROR level, with the traceback, on the `protean.integrations.fastapi.middleware` logger.

______________________________________________________________________

## Enable it

`DomainContextMiddleware` emits HTTP wide events by default. They appear once logging is configured, which `domain.init()` does on its own:

```
from fastapi import FastAPI

from protean import Domain
from protean.integrations.fastapi import DomainContextMiddleware

identity_domain = Domain(name="Identity")
```

```
catalogue_domain = Domain(name="Catalogue")
```

```
# fragment
app = FastAPI()
app.add_middleware(
    DomainContextMiddleware,
    route_domain_map={
        "/customers": identity_domain,
        "/products": catalogue_domain,
    },
)
```

No other wiring is required. The logger name (`protean.access.http`) is pre-configured at INFO by `Domain.configure_logging()`.

______________________________________________________________________

## Tune via `domain.toml`

```
[logging.http]
enabled = true
exclude_paths = ["/healthz", "/readyz", "/metrics"]
log_request_headers = false
log_response_headers = false
```

| Key                    | Default | Effect                                                                                         |
| ---------------------- | ------- | ---------------------------------------------------------------------------------------------- |
| `enabled`              | `true`  | Master switch. Set to `false` to suppress HTTP wide events entirely.                           |
| `exclude_paths`        | `[]`    | Paths (exact match) that never emit. Use for liveness probes and high-volume health endpoints. |
| `log_request_headers`  | `false` | Include the full request headers dict. Redaction still applies to tokens and cookies.          |
| `log_response_headers` | `false` | Include the full response headers dict. Redaction still applies.                               |

See the [reference](https://docs.proteanhq.com/dev/reference/logging/#logginghttp) for full schema details.

### Override per-middleware

Explicit constructor arguments on `DomainContextMiddleware` override the domain config for that middleware instance:

```
# fragment
my_domain = Domain(name="Shop")
app.add_middleware(
    DomainContextMiddleware,
    route_domain_map={"/api": my_domain},
    emit_http_wide_event=True,
    exclude_paths=["/api/internal/ping"],
    log_request_headers=True,
)
```

Passing `None` (the default) defers to `[logging.http]`. An explicit `True`/`False` or list that you pass overrides the config.

______________________________________________________________________

## Enrich with business context

Use the same `bind_event_context()` API as domain handlers. Bindings made inside a FastAPI endpoint are added to both the HTTP wide event *and* any domain wide events emitted by commands dispatched during the request:

```
from dataclasses import dataclass
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from protean.utils.globals import current_domain
from protean.utils.logging import bind_event_context

class PlaceOrderRequest(BaseModel):
    customer_id: str
    book_id: str
    device_platform: str


@dataclass
class User:
    id: str
    tier: str


def get_user() -> User:
    # Stands in for your authentication dependency.
    return User(id="user-42", tier="gold")


router = APIRouter()


@router.post("/orders")
async def place_order(
    request: PlaceOrderRequest, user: Annotated[User, Depends(get_user)]
):
    bind_event_context(
        user_id=user.id,
        user_tier=user.tier,
        device_platform=request.device_platform,
    )
    current_domain.process(
        PlaceOrder(**request.model_dump(exclude={"device_platform"}))
    )
    return {"ok": True}
```

The resulting `access.http_completed` event now carries `user_id`, `user_tier`, and `device_platform` alongside the framework fields. So does the `access.handler_completed` event emitted by `PlaceOrderHandler`.

### Framework fields are protected

Keys that collide with framework-reserved HTTP fields (`http_method`, `http_status`, `request_id`, etc.) or stdlib `LogRecord` attributes are dropped before emission. Application code cannot accidentally (or intentionally) overwrite `http_status=200` with a value of its own. See the [concept page](https://docs.proteanhq.com/dev/concepts/observability/logging/#how-protean-builds-wide-events-automatically) for why.

______________________________________________________________________

## Correlate HTTP and domain events

Every HTTP response echoes `X-Request-ID` back to the caller, even a 500 response that Protean generates for an unhandled exception. Query your log aggregator by that value to get every log line for a single request:

```
{logger=~"protean.access.*"}
  | json
  | request_id="req-7a2b4f"
```

One HTTP event plus every domain event emitted during the same request. If your incoming client already sends `X-Request-ID`, the middleware reuses it (truncated to 200 characters for safety); otherwise it generates a hex UUID.

For multi-service setups, pass through `X-Correlation-ID` as well: the middleware extracts it first, falling back to `X-Request-ID`. See [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md) for how the IDs propagate across services.

______________________________________________________________________

## Combine with tail sampling

HTTP requests can have much higher volume than domain operations (scanners, health checks, bots). `Domain.configure_logging` applies the [tail sampling config](https://docs.proteanhq.com/dev/guides/server/logging/#control-wide-event-volume-with-tail-sampling) to the `protean.access.http` logger as well as to `protean.access`. The framework sets no `status` and no `message_type` on an HTTP wide event. The slow and critical-stream rules match it only when the app binds one of those fields with `bind_event_context()`. With `always_keep_errors` on, the error rule keeps every 5xx and unhandled exception. `default_rate` samples the rest.

A common production shape:

```
[logging.sampling]
enabled = true
default_rate = 0.01          # keep 1% of happy-path requests
always_keep_errors = true    # all 5xx and unhandled exceptions
always_keep_slow = true      # domain handlers over the threshold
critical_streams = ["*.Payment*", "*.Auth*"]  # domain message types
```

Combined with `[logging.http].exclude_paths` for liveness probes, this config typically cuts HTTP wide event volume by 95 %+ and still keeps every error.

______________________________________________________________________

## See also

- **[Logging guide](https://docs.proteanhq.com/dev/guides/server/logging/index.md)**: Configuring the framework logger, `bind_event_context()` on domain handlers.
- **[Logging reference](https://docs.proteanhq.com/dev/reference/logging/#proteanaccesshttp)**: full field schema for `access.http_completed` and `access.http_failed`.
- **[Logging concepts](https://docs.proteanhq.com/dev/concepts/observability/logging/#two-layers-of-wide-events)**: why the HTTP and domain layers are separate loggers.
- **[Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md)**: how `correlation_id` propagates across HTTP headers, commands, events, and log records.
- **[ADR-0010: Logging overhaul and wide event architecture](https://docs.proteanhq.com/dev/adr/0010-logging-overhaul-and-wide-event-architecture/index.md)**: design rationale for the two-layer split and the `bind_event_context` dual-write.
