# Configuration

Applies to: DDD · CQRS · Event Sourcing

You can configure Protean in two ways: pass a dictionary to the Domain object, or write a configuration file.

Protean ignores a top-level key or table it does not know, and gives no warning. A `[broker]` table, for example, is dropped, because the key is `brokers`. Protean reads the overlay table that `PROTEAN_ENV` names in full, unknown keys included.

## Direct Configuration

Pass a configuration dictionary when initializing the Domain object:

```
domain = Domain(config={"identity_type": "uuid", "event_processing": "sync"})
```

With `config`, Protean reads no configuration file. It merges the dictionary over the default configuration and applies the `PROTEAN_ENV` overlay described in [Multiple Environments](#multiple-environments). It leaves `${VAR}` placeholders as literal text. See [Environment variables](#environment-variables).

## Configuration Files

Configuration can be supplied in a TOML file. The search starts at the domain's [root path](https://docs.proteanhq.com/dev/reference/domain-elements/domain-constructor/#root_path) and covers that folder and its two parent folders. In each folder, Protean takes the first of these files that exists:

1. `.domain.toml`
1. `domain.toml`
1. `pyproject.toml` (under the `[tool.protean]` section)

A `pyproject.toml` with no `[tool.protean]` table still ends the search, and the domain gets the default configuration.

When none of these files exists, Protean uses its default configuration. `Domain.init()` then logs the directory it searched, once, at `DEBUG` level on the `protean.domain.config` logger.

### Generating a new configuration file

The [`protean new`](https://docs.proteanhq.com/dev/reference/cli/project/new/index.md) command writes a `domain.toml` configuration file into the new project.

The sample below shows each section. It differs from the file `protean new` writes:

```
debug = true
testing = true
secret_key = "tvTpk3PAfkGr5x9!2sFU%XpW7bR8cwKA"
identity_strategy = "uuid"
identity_type = "string"
event_processing = "sync"
command_processing = "sync"

[databases.default]
provider = "memory"

[databases.memory]
provider = "memory"

[brokers.default]
provider = "inline"

[caches.default]
provider = "memory"

[event_store]
provider = "memory"

[custom]
foo = "bar"

[staging]
event_processing = "async"
command_processing = "sync"

[staging.databases.default]
provider = "sqlite"
database_uri = "sqlite:///test.db"

[staging.brokers.default]
provider = "redis_pubsub"
URI = "redis://staging.example.com:6379/2"

[staging.custom]
foo = "qux"

[prod]
event_processing = "async"
command_processing = "async"

[prod.databases.default]
provider = "postgresql"
database_uri = "postgresql://postgres:postgres@localhost:5432/postgres"

[prod.brokers.default]
provider = "redis_pubsub"
URI = "redis://prod.example.com:6379/2"

[prod.event_store]
provider = "message_db"
database_uri = "postgresql://message_store@localhost:5433/message_store"

[prod.custom]
foo = "quux"

[prod.telemetry]
enabled = true
service_name = "my-service"
exporter = "otlp"
endpoint = "http://otel-collector:4317"
```

## Environment variables

A string value in a configuration file can take its content from environment variables:

```
[databases.default]
provider = "postgresql"
database_uri = "postgresql://${DB_USER|postgres}@${DB_HOST|localhost}:5432/myapp"

[production.databases.default]
database_uri = "${DATABASE_URL}"
```

- `${NAME}`: Protean replaces the placeholder with the value of `NAME`. When `NAME` is unset, loading the file raises `ConfigurationError`.
- `${NAME|default}`: Protean uses the text after `|` when `NAME` is unset. A variable set to an empty string counts as set.

One string can hold several placeholders mixed with other text. Protean replaces placeholders in tables, nested tables and lists of strings.

Protean applies the `PROTEAN_ENV` overlay first and then replaces the placeholders. A placeholder in an overlay that is not active raises nothing.

The result is always a string. A key that needs a number or a boolean gets the text, so set one from the environment only where the key's description says it takes a string.

Only a configuration file is substituted. In a dictionary passed as `config`, `${NAME}` stays as literal text.

## Basic Configuration Parameters

### `debug`

Protean stores `debug` on `domain.config` for the application's own use. It acts only on a `[debug]` table, which it applies as an overlay when `PROTEAN_ENV` is `debug`. See [Multiple Environments](#multiple-environments).

Default: `None`

### `testing`

Protean stores `testing` on `domain.config` for the application's own use. It acts only on a `[testing]` table, which it applies as an overlay when `PROTEAN_ENV` is `testing`. See [Multiple Environments](#multiple-environments).

Default: `None`

### `secret_key`

Protean stores `secret_key` on `domain.config` for the application's own use. It acts only on a `[secret_key]` table, which it applies as an overlay when `PROTEAN_ENV` is `secret_key`. A secret key should be a long random `bytes` or `str`.

You can generate a secret key with the following command:

```
> python -c 'import secrets; print(secrets.token_hex())'
c4bf0121035265bf44657217c33a7d041fe9e505961fc7da5d976aa0eaf5cf94
```

*Do not reveal your secret key when posting questions or committing code.*

### `env`

Reserved for informational use. Protean does not read `env` to pick the environment overlay (`[staging]`, `[prod]`, etc.) to apply. Only the `PROTEAN_ENV` environment variable picks the overlay, as described in [Multiple Environments](#multiple-environments). Setting `env` in `domain.toml` has no effect on Protean's own behavior.

Default: `None`

### `identity_strategy`

The strategy Protean uses when it generates an identity value. One identifier can use its own function when it is declared with [`field(identifier=True, default_factory=...)`](https://docs.proteanhq.com/dev/reference/fields/arguments/#identifiers-declared-with-field).

Supported options are `uuid` and `function`.

If you set `identity_strategy` to `function`, you must specify `identity_function` when you initialize the domain object.

On the `function` strategy with the `string` identity type, `Domain.init()` raises `ConfigurationError` for a concrete aggregate, entity or database-backed projection that relies on the added `id`. Declare its identifier with a length: `id: str = field(identifier=True, max_length=N, default_factory=...)`. An `auto()` identifier annotated `str` on a concrete aggregate, entity or database-backed projection needs a `max_length` on this strategy.

Default: `uuid`

### `identity_type`

The type of the identity value. The annotation of an [`auto()`](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#auto) identifier has to match it: `str` for `string`, `int` for `integer`, and `uuid.UUID` or `str` for `uuid`.

Supported options are `integer`, `string`, and `uuid`.

Default: `string`

Note

On a SQL provider (SQLite, PostgreSQL, MySQL/MariaDB or MSSQL), an `integer` identity cannot use the `uuid` strategy. That strategy makes a 128-bit integer, and the integer column an `integer` domain gets cannot hold it. Use one of these:

- `identity_strategy = "function"`, with an `identity_function` that returns integers that fit the column. The id is set when the object is created.
- An identifier declared as [`field(identifier=True, default_factory=...)`](https://docs.proteanhq.com/dev/reference/fields/arguments/#identifiers-declared-with-field), annotated `int`, with a function that returns integers that fit the column.

Otherwise `Domain.init()` raises `ConfigurationError`, naming the aggregate, entity or projection and its provider. An element whose custom database model declares the identity column is not checked, because the model sets that column's type. The integer column is `INTEGER`. It holds values up to 2147483647, except on SQLite, which stores larger values. The memory provider holds the 128-bit value. Elasticsearch stores it as a string, so it loads back as a string. The rule does not apply to either provider.

### `command_processing`

Whether to process commands synchronously or asynchronously.

Supported options are `sync` and `async`.

Default: `async`

Note

The `domain.toml` that `protean new` generates sets `command_processing = "sync"`, so a new project processes commands synchronously. The framework default is `async`.

The `asynchronous` argument of `domain.process()` changes the result as follows:

- A command is asynchronous when you pass `asynchronous=True`, or when you omit the argument and the mode is `async`. For an asynchronous command, `process` raises `ConfigurationError` and stores nothing when a stream subscription reads the command's stream category and the [outbox](#outbox) is off. The first command handler registered for the category chooses the subscription. When the process has no command handler for the category, its [server configuration](https://docs.proteanhq.com/dev/reference/server/configuration/index.md) chooses it.
- With `sync`, Protean itself handles every other command that has a registered handler, also one submitted with `asynchronous=True`. Inside a Unit of Work, a command submitted with `asynchronous=True` runs after the commit and `process` returns `None`.
- With `sync`, a command with no registered handler goes to the engine only when you submit it with `asynchronous=True`. Otherwise Protean stores the command, and the engine skips it.
- With `async`, `asynchronous=False` handles the command at once.

### `command_default_timeout`

Default validity window, in seconds, applied to every command when no explicit `deadline`/`timeout` is passed to `domain.process()` and the handling command handler declares no `timeout` option. When the window elapses before a handler runs, the command is rejected (sync) or skipped without retry (async). See [Set a deadline](https://docs.proteanhq.com/dev/guides/change-state/commands/#deadlines-and-timeouts).

Protean takes the deadline of a command from the first of these that is set:

1. The `deadline` or `timeout` argument of `domain.process()`
1. The deadline of the message that the current handler processes
1. The `timeout` option of the command's handler
1. `command_default_timeout`

`None` disables the default: commands never expire unless a deadline is requested explicitly or through a handler's `timeout` option.

Default: `None`

### `event_processing`

Whether to process events synchronously or asynchronously.

Supported options are `sync` and `async`.

Default: `async`

Note

The `domain.toml` that `protean new` generates sets `event_processing = "sync"`, so a new project processes events synchronously. The framework default is `async`.

### `message_processing`

Whether to process incoming messages from external brokers (subscribers) synchronously or asynchronously.

Supported options are `sync` and `async`.

Default: `async`

### `source_uri`

Sets the `source` attribute of each CloudEvent that `Message.to_cloudevent()` creates while a domain context is active. Without an active context, Protean cannot read the setting. When the setting is absent or cannot be read, `source` is the first of these values that applies:

1. **A domain context is active**: `urn:protean:<domain_name>`, from the domain's name in lowercase, with an underscore for each run of spaces or punctuation inside the name. `My App` and `My-App` give `urn:protean:my_app`. CamelCase words are not separated, so `MyApp` gives `urn:protean:myapp`.
1. **The message has a stream category that does not start with `::`**: `urn:protean:<domain-part>`, from the text before the first `::` in the category. A category with no `::` is used whole, so `user` gives `urn:protean:user`.
1. **Neither applies**: `urn:protean:unknown`.

Default: `None`

### `lenient_deserialization`

When `true`, deserializing a stored event or command payload drops fields that no longer exist on the current class (recording their names under `metadata.extensions["_dropped_fields"]`) instead of raising a `DeserializationError`. Useful when reading legacy payloads written before a field was removed, without an upcaster.

The dropped-field record is read-time observability on the deserialized message: it is not written back to the event store and, being `_`-prefixed, is not emitted as a CloudEvents extension. Dropping only removes unknown fields, so a payload still missing a required field raises as usual.

The default is strict: an unknown field raises, so a typo or genuine schema drift is not silently swallowed. A per-event `lenient` class keyword (`class X(Event, lenient=True/False)`) overrides this config for a specific class. Field-rename [`renamed_from`](https://docs.proteanhq.com/dev/reference/fields/arguments/#renamed_from) aliases resolve first, so a renamed old key is kept, not dropped.

Default: `false`

### `snapshot_threshold`

The number of new events after which a load of an event-sourced aggregate writes a snapshot. The setting applies only to event-sourced aggregates.

A load of the latest version counts the events since the last snapshot, or all events when no usable snapshot exists. It writes a snapshot when the count meets or exceeds this value. A load that starts from a snapshot also needs at least two new events, so after the first snapshot a threshold of 1 acts as 2.

Default: `10`

### `field_defaults`

Domain-level defaults applied to fields that leave an option unset. Today it holds one key, `sanitize`, the default for `str` fields declared without an explicit `sanitize=` kwarg.

```
[field_defaults]
sanitize = false
```

The framework default is `false`: a String/Text field with no `sanitize=` kwarg stores the raw input (sanitization is a display-layer concern, encoded where output is rendered). Set `sanitize = true` to sanitize every unset String/Text field across the domain instead.

Precedence is field kwarg > this domain default > framework default. A field that passes `sanitize=True` or `sanitize=False` always wins over the domain default, so a domain default of `true` still lets a single field opt out with `sanitize=False`.

A field with no `sanitize=` reads the setting each time it validates a value, also when Protean loads the value from a database or replays an event. After a domain sets `sanitize = true`, Protean sanitizes stored text on its next load. Sanitizing can make text longer. A value that grows past the field's `max_length` fails to load.

The value is checked when the domain loads its config. `sanitize` must be a boolean, or one of the strings `true`/`1`/`yes`/`on`/`false`/`0`/`no`/`off`, or the empty string, which reads as false. The string spellings are there because env-var interpolation always yields a string: `sanitize = "${SANITIZE|false}"` arrives as `"false"`, and `"${SANITIZE|}"` with the variable unset arrives as `""`. Anything else raises [`CONFIG_INVALID_FIELD_DEFAULTS`](https://docs.proteanhq.com/dev/reference/init-diagnostics/#config-invalid-field-defaults). A typo is rejected rather than read as "do not sanitize", so it cannot quietly turn sanitization off.

Default: `{ sanitize = false }`

## Adapter Configuration

### `databases`

Database repositories are used to access the underlying data store for persisting and retrieving domain objects.

They are defined in the `[databases]` section.

```
[databases.default]
provider = "memory"

[databases.memory]
provider = "memory"

[databases.sqlite]
provider = "sqlite"
database_uri = "sqlite:///test.db"
```

You can define as many databases as you need. The `default` key identifies the default database. Protean uses it when you access the domain without naming a database.

The only other database defined by default is `memory`, which uses the [memory provider](https://docs.proteanhq.com/dev/reference/adapters/database/memory/#capabilities).

To assign an aggregate a specific database, name the persistence store defined here in its `database` option. An entity uses its aggregate's database.

```
class User(Aggregate, database="sqlite"):  # (1)
    name: str | None = field(max_length=50, default=None)
    email: str | None = field(max_length=254, default=None)
```

1. `sqlite` is the key of the database definition in the `[databases.sqlite]` section.

SQLAlchemy providers (`postgresql`, `mssql`, `mysql`) accept pool tuning keys directly on the `[databases.<name>]` block:

| Key                 | Default | Purpose                                                                                                                    |
| ------------------- | ------- | -------------------------------------------------------------------------------------------------------------------------- |
| `pool_size`         | `5`     | Base connections kept open per worker                                                                                      |
| `max_overflow`      | `10`    | Additional temporary connections beyond `pool_size`                                                                        |
| `pool_recycle`      | unset   | Recycle connections older than N seconds                                                                                   |
| `null_sort_indexes` | `true`  | Build a sort index for each declared `Index` on an optional field (SQLite, MySQL 8.0.13 and later, MariaDB and SQL Server) |

Setting `pool_size` below `5` makes `Domain.init()` log a `LOW_POOL_SIZE` warning (suppressed when `PROTEAN_ENV` is `development`, `test` or `testing`). `protean check` does not report it.

Read more in [Adapters → Database](https://docs.proteanhq.com/dev/reference/adapters/database/index.md) or the full catalogue in [Server Hardening reference](https://docs.proteanhq.com/dev/reference/server/hardening/#connection-pools).

### `caches`

This section holds definitions for cache infrastructure.

```
[caches.default]
provider = "memory"

[caches.redis]
provider = "redis"
URI = "redis://127.0.0.1:6379/2"
TTL = 300
max_connections = 50
socket_timeout = 5
socket_connect_timeout = 5
retry_on_timeout = true
```

Default provider: `memory`

Redis caches forward `max_connections`, `socket_timeout`, `socket_connect_timeout`, and `retry_on_timeout` to the underlying `redis.ConnectionPool`.

Read more in [Adapters → Cache](https://docs.proteanhq.com/dev/reference/adapters/cache/index.md) section.

### `brokers`

This section holds configurations for message brokers.

```
[brokers.default]
provider = "inline"

[brokers.redis]
provider = "redis"
URI = "redis://127.0.0.1:6379/0"
max_connections = 50
socket_timeout = 5
socket_connect_timeout = 5
retry_on_timeout = true
```

Default provider: `inline`

The Redis Streams broker (`redis`) forwards the same pool keys as the Redis cache to `redis.ConnectionPool`. The Redis PubSub broker (`redis_pubsub`) reads only `URI`.

Read more in [Adapters → Broker](https://docs.proteanhq.com/dev/reference/adapters/broker/index.md) section.

### `event_store`

This section defines the event store, which stores event and command messages.

```
[event_store]
provider = "message_db"
database_uri = "postgresql://message_store@localhost:5433/message_store"
max_connections = 20
```

Note that there can be only one event store per domain.

Default provider: `memory`

MessageDB forwards `max_connections` from the `[event_store]` settings to cap the connection pool used for event reads and writes.

Read more in [Adapters → Event Store](https://docs.proteanhq.com/dev/reference/adapters/eventstore/index.md) section.

### `server`

This section configures the Protean server (async message processing engine). It controls subscription behavior, outbox processing, and handler-specific settings.

```
[outbox]
enabled = true                            # Stream subscriptions read what the outbox publishes

[server]
# Default subscription settings (example values)
default_subscription_type = "stream"      # "stream" or "event_store"
# The profile fills only fields the server defaults leave unset, such as circuit_breaker_threshold
default_subscription_profile = "production"
messages_per_tick = 100                   # Messages per processing cycle
drain_timeout = 10                        # Seconds to wait for in-flight handlers on shutdown
reclaim_idle_seconds = 120                # Seconds a pending Redis entry waits before a new consumer claims it

# StreamSubscription settings (example values)
[server.stream_subscription]
blocking_timeout_ms = 5000    # Blocking read timeout
max_retries = 3               # Attempts before DLQ, the first included
retry_delay_seconds = 1       # Delay between retries
enable_dlq = true             # Enable dead letter queue

# EventStoreSubscription settings (example values)
[server.event_store_subscription]
position_update_interval = 10  # Messages between position writes
max_retries = 3                # Retries before marking exhausted
retry_delay_seconds = 1        # Delay between recovery retries
enable_recovery = true         # Enable periodic recovery pass
recovery_interval_seconds = 30 # Interval between recovery sweeps
gap_timeout_seconds = 5        # $all subs: hold at a global_position gap this long before abandoning it

# BrokerSubscription settings (example values)
[server.broker_subscription]
max_retries = 3               # Attempts before DLQ, the first included
retry_delay_seconds = 1       # Delay between retries
enable_dlq = true             # Enable dead letter queue

# Version conflict auto-retry
# Retries ExpectedVersionError at the handler level before
# the error reaches the subscription retry/DLQ pipeline
[server.version_retry]
enabled = true               # Enable/disable auto-retry
max_retries = 3              # Fast retries before propagating
base_delay_seconds = 0.05    # 50ms initial backoff
max_delay_seconds = 1.0      # Cap backoff at 1 second

# Transient-failure auto-retry (distinct from version_retry)
# Retries handlers that fail with transient infrastructure errors
# before the error reaches the subscription retry/DLQ pipeline.
# Opt-in: disabled by default. Per-handler retries=/backoff=/
# retry_exceptions= options override these.
[server.transient_retry]
enabled = false              # Off by default; turn on to retry transient errors
max_retries = 3              # Retries before propagating
backoff = "exponential"      # exponential | linear | fixed
base_delay_seconds = 0.1     # Initial backoff delay
max_delay_seconds = 5.0      # Cap backoff at 5 seconds
# Only genuinely transient exceptions belong here. Dotted paths or
# bare builtin names.
exceptions = [
    "builtins.ConnectionError",
    "builtins.TimeoutError",
    "protean.exceptions.SendError",
]

# DLQ maintenance (retention + alerting)
# Off by default; opt in by setting enabled = true.
[server.dlq]
enabled = false              # Master switch for the maintenance task
retention_hours = 168        # Trim DLQ entries older than this (default: 7 days)
alert_threshold = 100        # Warn when a DLQ stream reaches this depth
check_interval_seconds = 60  # How often the maintenance cycle runs
alert_callback = "myapp.alerts.notify_oncall"  # Optional dotted path, called on breach

# Kubernetes-compatible health HTTP server
# Enabled by default on port 8080. An engine in test mode never starts it.
# Set enabled = false for an embedded engine.
[server.health]
enabled = true               # Start the built-in health server
host = "127.0.0.1"           # Bind address (loopback; use "0.0.0.0" to expose)
port = 8080                  # Listen port
port_auto_increment = false  # Try 8081, 8082, ... if the port is taken

# Two-lane event/command routing (backfill vs. primary stream)
# Off by default; opt in by setting enabled = true.
[server.priority_lanes]
enabled = false               # Off by default; enable two-lane routing
threshold = 0                 # Priority below this routes to the backfill lane
backfill_suffix = "backfill"  # Suffix for the backfill stream/DLQ

# Handler-specific overrides
[server.subscriptions.OrderEventHandler]
profile = "fast"
messages_per_tick = 50
# Per-subscription DLQ overrides (inherit from [server.dlq] when unset)
dlq_retention_hours = 72
dlq_alert_threshold = 25

[server.subscriptions.InventoryProjector]
subscription_type = "event_store"
profile = "projection"
```

`Domain.init()` logs a warning for a key directly under `[server]`, or in a `[server.subscriptions.<HandlerName>]` section, that Protean does not read. The key has no effect.

#### Subscription Profiles

A profile is a named set of subscription settings. The built-in profiles are `production`, `fast`, `batch`, `debug` and `projection`. See [Available Profiles](https://docs.proteanhq.com/dev/reference/server/configuration/#available-profiles) for what each one is for.

A `[server.profiles.<name>]` table defines a custom profile, which you can name wherever a built-in profile name is accepted. No custom profile is defined by default. See [Custom Profiles](https://docs.proteanhq.com/dev/reference/server/configuration/#custom-profiles).

[Server Configuration](https://docs.proteanhq.com/dev/reference/server/configuration/index.md) lists every subscription option.

#### Version Retry

The `[server.version_retry]` section configures the retries of a handler that fails with `ExpectedVersionError`.

| Key                  | Type  | Default | Description                                                                                      |
| -------------------- | ----- | ------- | ------------------------------------------------------------------------------------------------ |
| `enabled`            | bool  | `true`  | Retry a version conflict inside the handler. When `false`, the error leaves the handler at once. |
| `max_retries`        | int   | `3`     | Retries after the first attempt.                                                                 |
| `base_delay_seconds` | float | `0.05`  | Wait before the first retry. Each further retry doubles it.                                      |
| `max_delay_seconds`  | float | `1.0`   | Longest wait before a retry.                                                                     |

When `[server.version_retry]` is not a table, or holds a value that is not a number, Protean uses the defaults. It logs one warning for each distinct `[server]` table.

Only the outermost handler reruns. A handler called inside an active Unit of Work runs once, whatever `[server.version_retry]`, `[server.transient_retry]` and its own `retries` say. Protean still checks its [transient retry](#transient-retry) settings before it runs, and raises `ConfigurationError` for the same values as it does for an outermost handler.

See [Version conflict auto-retry](https://docs.proteanhq.com/dev/guides/server/error-handling/#version-conflict-auto-retry).

#### Transient Retry

The `[server.transient_retry]` section configures the retries of a handler that fails with a transient infrastructure error. It is **disabled by default**. A handler's `retries`, `backoff` and `retry_exceptions` options override `max_retries`, `backoff` and `exceptions`. A `retries` value above 0 turns the retry on for that handler, and `0` turns it off.

| Key                  | Type      | Default                                                                                 | Description                                                                                                                      |
| -------------------- | --------- | --------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| `enabled`            | bool      | `false`                                                                                 | Retry transient errors in every command handler, event handler and projector.                                                    |
| `max_retries`        | int       | `3`                                                                                     | Retries after the first attempt.                                                                                                 |
| `backoff`            | str       | `"exponential"`                                                                         | How the wait grows. `"exponential"` doubles it, `"linear"` adds `base_delay_seconds` each time, and `"fixed"` keeps it the same. |
| `base_delay_seconds` | float     | `0.1`                                                                                   | Wait before the first retry.                                                                                                     |
| `max_delay_seconds`  | float     | `5.0`                                                                                   | Longest wait before a retry.                                                                                                     |
| `exceptions`         | list[str] | `["builtins.ConnectionError", "builtins.TimeoutError", "protean.exceptions.SendError"]` | Exceptions that count as transient, as dotted paths or bare builtin names.                                                       |

When `[server.transient_retry]` is not a table, or holds a value that is not a number, Protean uses the defaults and logs a warning. When the retry is active for a handler, an exception path that Protean cannot import raises `ConfigurationError`. A handler called inside an active Unit of Work [runs once](#version-retry).

See [Transient retry](https://docs.proteanhq.com/dev/guides/server/error-handling/#transient-retry).

#### DLQ Maintenance

The `[server.dlq]` section configures a periodic maintenance task that trims old DLQ entries and alerts when DLQ streams grow deep. It is **disabled by default**, set `enabled = true` to activate it. Requires a broker that implements the DLQ contract (such as the inline and Redis Streams brokers). The Redis PubSub broker does not. With `enabled = true`, the engine raises `ConfigurationError` at startup when no configured broker supports dead-letter queues. The Redis broker trims with `XTRIM MINID`. The inline broker reads the failure time stored on each entry.

| Key                      | Type | Default | Description                                                                                                             |
| ------------------------ | ---- | ------- | ----------------------------------------------------------------------------------------------------------------------- |
| `enabled`                | bool | `false` | Master switch. When `true`, the Engine starts the maintenance task. A string such as `"true"` or `"off"` is also valid. |
| `retention_hours`        | int  | `168`   | Trim DLQ entries older than this window (default 7 days).                                                               |
| `alert_threshold`        | int  | `100`   | Emit a `WARNING` log and invoke `alert_callback` when a DLQ stream reaches this depth.                                  |
| `check_interval_seconds` | int  | `60`    | How often the maintenance cycle runs.                                                                                   |
| `alert_callback`         | str  | None    | `None`                                                                                                                  |

With `enabled = true`, the engine raises `ConfigurationError` when it starts if:

- `retention_hours`, `alert_threshold` or `check_interval_seconds` is not a positive whole number. A string that holds a whole number, such as `"24"`, is valid, so a `"${VAR}"` reference works. The number `24.0` is valid, and the string `"24.0"` raises. A boolean, a fraction, zero and a negative number raise.
- `alert_callback` is set to a value that is not a string.

With `enabled = false`, the engine does not check these values. An invalid `enabled` value always raises `ConfigurationError`, and so does a `dlq` value that is not a table, such as `dlq = "on"`. `protean eventstore dlq replay` and `protean.testing.drain()` each build an engine, so they raise the same errors.

`enabled` accepts a boolean or one of these strings:

- `"true"`, `"1"`, `"yes"` and `"on"` turn the task on.
- `"false"`, `"0"`, `"no"`, `"off"` and the empty string turn the task off.

The engine ignores letter case and surrounding whitespace in the string, so a `"${VAR}"` reference works. Any other value, such as the number `1` or the string `"enabled"`, raises `ConfigurationError` when the engine starts. The engine checks `enabled` before it checks the other values and the brokers.

When the import of the `alert_callback` module raises `ImportError` or `AttributeError`, the task runs without a callback and logs `dlq.callback_import_failed` at `WARNING`. When the import raises any other error, the engine starts without the task and logs `engine.dlq_maintenance_init_skipped` at `ERROR` with the traceback.

A handler's `[server.subscriptions.<HandlerName>]` block accepts `dlq_retention_hours` and `dlq_alert_threshold`, which override these values for its DLQ stream. Each override must be a positive integer. A string such as `"24"` raises `ConfigurationError`, so a `"${VAR}"` reference does not work there. See [StreamSubscription Options](https://docs.proteanhq.com/dev/reference/server/configuration/#streamsubscription-options).

For the operational workflow (discover, inspect, replay, purge) see [Dead Letter Queues](https://docs.proteanhq.com/dev/guides/server/dead-letter-queues/index.md).

#### Health Checks

The `[server.health]` section configures the built-in HTTP server used for Kubernetes liveness and readiness probes. The server is **enabled by default** on port `8080`.

| Key                   | Type | Default       | Description                                                                                                                                                       |
| --------------------- | ---- | ------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `enabled`             | bool | `true`        | Start the health HTTP server. An engine in test mode never starts it. Set to `false` for an embedded engine.                                                      |
| `host`                | str  | `"127.0.0.1"` | Bind address. Defaults to loopback so probes are not exposed off-host; set `"0.0.0.0"` for out-of-pod probes.                                                     |
| `port`                | int  | `8080`        | Listen port.                                                                                                                                                      |
| `port_auto_increment` | bool | `false`       | When `true`, if `port` is already bound the server walks up (`8081`, `8082`, ...) until it finds a free one. Lets several engines share a host without colliding. |

The server exposes `GET /healthz`, `GET /livez`, `GET /readyz`, and `POST /drainz`. `/drainz` asks the engine in that process to stop taking new work while in-flight work finishes, without shutting the engine down. `/readyz` then reports not-ready so a load balancer stops routing to the pod. Its `drained` field turns `true` once that engine has no batch in flight. For the probe response bodies, readiness semantics, draining, and FastAPI router factory, see [Server Hardening reference](https://docs.proteanhq.com/dev/reference/server/hardening/#health-checks).

#### Claiming Unhandled Messages

`server.reclaim_idle_seconds` sets how long a Redis stream entry must stay unacknowledged before a starting subscription claims it. See [`server.reclaim_idle_seconds`](https://docs.proteanhq.com/dev/reference/server/hardening/#serverreclaim_idle_seconds) for the default and how to choose a value.

#### Priority Lanes

The `[server.priority_lanes]` section configures two-lane event/command routing: production messages flow through the primary stream while bulk/migration messages are routed to a separate backfill stream. It is **disabled by default**: set `enabled = true` to activate it.

| Key               | Type | Default      | Description                                                                                                |
| ----------------- | ---- | ------------ | ---------------------------------------------------------------------------------------------------------- |
| `enabled`         | bool | `false`      | Whether to activate priority lanes. When `false`, all messages use a single stream regardless of priority. |
| `threshold`       | int  | `0`          | Priority values strictly below this threshold are routed to the backfill lane.                             |
| `backfill_suffix` | str  | `"backfill"` | Suffix appended to the stream category to form the backfill stream name.                                   |

Read more in [Priority Lanes](https://docs.proteanhq.com/dev/concepts/async-processing/priority-lanes/index.md) and [Using Priority Lanes](https://docs.proteanhq.com/dev/guides/server/using-priority-lanes/index.md).

### `outbox`

This section configures the transactional outbox. `enabled` turns it on or off:

- **On**: Protean writes each event to an outbox table in the caller's transaction. It also writes each asynchronous command that the server reads from the broker. The outbox processor publishes the rows to the broker, and stream subscriptions read them there.
- **Cost of on**: Each managed database provider needs an outbox table. Each event adds one row, and a published event adds one more per external broker. An outbox processor has to run.
- **On with `event_processing = "sync"`**: A running server runs each stream event handler, projector and process manager a second time for the same event.
- **Off**: Stream handlers run only under synchronous processing, in the process that raises the event or submits the command.

`enabled` has no default value. When it is unset and no deprecated setting turns the outbox on, the outbox is off and a stream handler raises `ConfigurationError` at `init()`:

| `enabled`                                            | Stream handler, synchronous processing | Stream handler, asynchronous processing |
| ---------------------------------------------------- | -------------------------------------- | --------------------------------------- |
| `true`                                               | Accepted                               | Accepted                                |
| `false`                                              | Accepted                               | Raises                                  |
| unset, and no deprecated setting turns the outbox on | Raises                                 | Raises                                  |

`command_processing` sets the mode of a command handler. `event_processing` sets the mode of an event handler, a projector and a process manager. The check covers a handler that takes `stream` from its own options, from a profile or from a server setting. A subscriber reads a broker directly and needs no outbox.

An outbox that nothing reads also raises `ConfigurationError` at `init()`. A stream `default_subscription_type`, a stream handler or a configured broker listed in `external_brokers` counts as a reader. [Configuration validation](https://docs.proteanhq.com/dev/reference/server/configuration/#configuration-validation) shows each error.

Deprecated settings

While `enabled` is unset, `enable_outbox = true` and `default_subscription_type = "stream"` each turn the outbox on and emit `RemovedInProtean021Warning`. Protean 0.21.0 removes both switches. Set `enabled = true` under `[outbox]` instead. `default_subscription_type` keeps its effect on subscriptions.

With the outbox on, the server raises `ConfigurationError` at startup when a managed database provider has no outbox table. The check includes a provider that stores no aggregate. [`protean db setup`](https://docs.proteanhq.com/dev/reference/cli/data/database/index.md) creates the table.

The server runs outbox processors only for a managed provider that a concrete aggregate names in its `database` option. An aggregate with no `database` option counts for the `default` provider. An event-sourced aggregate counts too.

```
[server]
default_subscription_type = "stream"  # Handlers read what the outbox publishes

# Every value below except `enabled` is the default.
[outbox]
enabled = true             # Turns the outbox on
broker = "default"         # Target broker for publishing
external_brokers = []      # Brokers that also receive published events
messages_per_tick = 50     # Messages per processing cycle
tick_interval = 0.01       # Seconds between cycles
# max_tick_interval = 30   # Longest wait of an idle processor, off when unset

[outbox.retry]
max_attempts = 3           # Failed publishes before the row is abandoned
base_delay_seconds = 1     # Wait after the first failed publish
max_backoff_seconds = 60   # Longest wait between publishes
backoff_multiplier = 2     # Growth of the wait after each failure
jitter = true              # Randomize each wait
jitter_factor = 0.25       # Spread of the random factor

[outbox.cleanup]
published_retention_hours = 168  # Keep published rows for 7 days
abandoned_retention_hours = 720  # Keep abandoned and discarded rows for 30 days
cleanup_interval_ticks = 86400   # Ticks between cleanup runs
batch_size = 5000                # Rows deleted per bounded batch
```

`[outbox]` keys:

| Key                 | Type      | Default     | Description                                                                                                                                                    |
| ------------------- | --------- | ----------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `enabled`           | bool      | None        | `None`                                                                                                                                                         |
| `broker`            | str       | `"default"` | Name of the configured broker that the outbox publishes every message to.                                                                                      |
| `external_brokers`  | list[str] | `[]`        | Broker names that also receive published events. See [External Event Dispatch](https://docs.proteanhq.com/dev/guides/server/external-event-dispatch/index.md). |
| `messages_per_tick` | int       | `50`        | Most rows the outbox processor claims in one tick.                                                                                                             |
| `tick_interval`     | float     | `0.01`      | Seconds between ticks.                                                                                                                                         |
| `max_tick_interval` | float     | None        | `None`                                                                                                                                                         |

With `external_brokers` set, each outbox processor claims only the rows whose `target_broker` names its broker. With it empty, a processor claims the rows of every broker.

`[outbox.retry]` keys:

| Key                   | Type  | Default | Description                                                                                                          |
| --------------------- | ----- | ------- | -------------------------------------------------------------------------------------------------------------------- |
| `max_attempts`        | int   | `3`     | Failed publishes before the row is marked `abandoned`, the first publish included. A value of `3` gives two retries. |
| `base_delay_seconds`  | float | `1`     | Wait after the first failed publish.                                                                                 |
| `max_backoff_seconds` | float | `60`    | Longest wait between two publishes.                                                                                  |
| `backoff_multiplier`  | float | `2`     | Factor that the wait grows by after each further failure. Must be at least 1.                                        |
| `jitter`              | bool  | `true`  | Randomize each wait.                                                                                                 |
| `jitter_factor`       | float | `0.25`  | Spread of the random factor, from 0 to 1.                                                                            |

After failed publish `n`, the processor waits `base_delay_seconds * backoff_multiplier ** (n - 1)` seconds, capped at `max_backoff_seconds`. With `jitter` on, it multiplies the wait by a random factor between `1 - jitter_factor` and `1 + jitter_factor`. The result never exceeds `max_backoff_seconds`. With the defaults, the two retries wait about 1 and 2 seconds.

The outbox processor raises `ConfigurationError` at startup for an unknown key under `[outbox.retry]` and for a value of the wrong type or out of range. `max_attempts` is a whole number of at least 1. Each delay is a finite number of at least 0.

`[outbox.cleanup]` keys:

| Key                         | Type | Default | Description                                                                                                                                                      |
| --------------------------- | ---- | ------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `published_retention_hours` | int  | `168`   | Age at which cleanup deletes a `published` row (7 days).                                                                                                         |
| `abandoned_retention_hours` | int  | `720`   | Age at which cleanup deletes an `abandoned` row without a partition key, or a `discarded` row (30 days).                                                         |
| `cleanup_interval_ticks`    | int  | `86400` | Outbox processor ticks between cleanup runs, capped at `10000`. See [Configure cleanup](https://docs.proteanhq.com/dev/guides/server/outbox/#configure-cleanup). |
| `batch_size`                | int  | `5000`  | Rows deleted per bounded cleanup batch.                                                                                                                          |

Cleanup runs as bounded `batch_size` deletes instead of one unbounded `DELETE`, so large backlogs clear without long lock holds. When cleanup runs standalone, each batch commits before the next.

Read more in [Server → Outbox Pattern](https://docs.proteanhq.com/dev/concepts/async-processing/outbox/index.md) section.

### `telemetry`

This section configures OpenTelemetry distributed tracing and metrics.

```
[telemetry]
enabled = true
service_name = "my-service"
exporter = "otlp"
endpoint = "http://localhost:4317"

[telemetry.resource_attributes]
"deployment.environment" = "production"
```

| Key                   | Type   | Default     | Description                                                   |
| --------------------- | ------ | ----------- | ------------------------------------------------------------- |
| `enabled`             | bool   | `false`     | Set up Protean's own tracer and meter providers and exporters |
| `service_name`        | string | domain name | Populates the OTel `service.name` resource attribute          |
| `exporter`            | string | `"otlp"`    | Span and metric exporter: `"otlp"` or `"console"`             |
| `endpoint`            | string | SDK default | OTLP collector endpoint (gRPC)                                |
| `resource_attributes` | table  | `{}`        | Additional OTel resource attributes                           |

When disabled (the default), Protean sets up no exporter. A global `TracerProvider` that the application sets still receives the spans of Protean's domain and engine code, and a global `MeterProvider` receives the metrics. These global providers need only the OpenTelemetry API and SDK packages. `pip install "protean[telemetry]"` installs both, with the exporters and the FastAPI instrumentation.

Read more in [OpenTelemetry Integration](https://docs.proteanhq.com/dev/guides/server/opentelemetry/index.md).

### `idempotency`

This section configures command idempotency deduplication. When configured with a Redis instance, `domain.process()` can detect and deduplicate repeated command submissions using caller-provided idempotency keys.

```
[idempotency]
redis_url = "redis://localhost:6379/5"  # Redis connection URL
ttl = 86400                              # Success entry TTL in seconds (default: 24 hours)
error_ttl = 60                           # Error entry TTL in seconds (default: 60s)
```

| Key         | Description                                                                                                       | Default            |
| ----------- | ----------------------------------------------------------------------------------------------------------------- | ------------------ |
| `redis_url` | Redis connection URL for the idempotency cache. When `None`, deduplication is disabled.                           | `None`             |
| `ttl`       | Time-to-live for accepted and successful idempotency entries (seconds). After expiry, the same key can be reused. | `86400` (24 hours) |
| `error_ttl` | Time-to-live for error entries (seconds). An error entry never blocks a retry.                                    | `60`               |

Without `redis_url` configured, idempotency deduplication is disabled and `domain.process()` works normally with no errors.

`domain.idempotency_store.check(key)` returns the entry of a key, or `None`. The entry's `status` is one of these:

| Status     | Meaning                                                                                                                                                                                                                    |
| ---------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `accepted` | The command is stored and waits for a worker. The entry's result is the position that `domain.process()` returned.                                                                                                         |
| `success`  | The command's handler succeeded, or the engine skipped an async command whose deadline had passed. An `accepted` entry keeps its result when a worker's subscription or `protean eventstore dlq replay` records `success`. |
| `error`    | `domain.process()` ran a sync handler that failed, or a command expired while it waited for the caller's Unit of Work to commit.                                                                                           |

When a worker handles a command whose key has no `accepted` entry, an event store subscription records the command's position in its stream as the result. `protean eventstore dlq replay` records the same result. A stream subscription records no result.

`domain.idempotency_store.flush()` deletes the keys under the `idempotency:` prefix and keeps every other key in the Redis database.

Read more in [Command Idempotency](https://docs.proteanhq.com/dev/patterns/command-idempotency/index.md).

### `consume_idempotency`

This section configures cleanup of the consume-side idempotency markers used by projectors and subscribers with `idempotent=True` to detect and skip already-processed messages (the `ProcessedMessage` marker; distinct from the command idempotency store above). See [ADR-0017](https://docs.proteanhq.com/dev/adr/0017-consume-side-idempotency-for-projectors/index.md).

```
[consume_idempotency.cleanup]
retention_hours = 168  # Prune markers older than this (default: 7 days)
batch_size = 5000      # Rows deleted per bounded cleanup batch
```

| Key                       | Description                                                      | Default        |
| ------------------------- | ---------------------------------------------------------------- | -------------- |
| `cleanup.retention_hours` | Prune `ProcessedMessage` markers older than this window (hours). | `168` (7 days) |
| `cleanup.batch_size`      | Rows deleted per bounded cleanup batch.                          | `5000`         |

Read more in [Projectors](https://docs.proteanhq.com/dev/guides/consume-state/projectors/index.md) and the [`protean idempotency cleanup`](https://docs.proteanhq.com/dev/reference/cli/data/idempotency/index.md) CLI command.

### `logging`

This section configures Protean's structured logging: level, output format, file rotation, slow-handler/slow-query thresholds, and redaction of sensitive fields.

```
[logging]
level = "INFO"
format = "auto"
```

Full key reference, redaction rules, and tail sampling: [Logging](https://docs.proteanhq.com/dev/reference/logging/index.md).

### `lint`

This section configures the diagnostics reported by `protean check`. All keys are optional.

```
[lint]
level = "warn"                        # exit-code severity floor
aggregate_size_limit = 5              # entities before AGGREGATE_TOO_LARGE
handler_breadth_limit = 5             # message types before HANDLER_TOO_BROAD
check_infra_imports = false           # flag domain modules importing protean.adapters
check_adapter_calls = false           # flag domain elements calling adapters directly
rules = ["my_app.lint.check_names"]   # dotted paths to custom rule callables
command_verbs = ["adjust", "void"]    # extra verbs for COMMAND_NOT_IMPERATIVE

[lint.suppressions]
UNHANDLED_EVENT = 3                    # grandfather the first 3 findings
```

| Key                     | Type      | Default  | Description                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| ----------------------- | --------- | -------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `level`                 | str       | `"warn"` | Exit-code severity floor for `protean check` and the check stage of `protean verify`. `"error"` fails only on errors; `"warn"` fails on errors and warnings; `"info"` fails on any error, warning, or info finding. A gating finding makes `protean check` exit `1` and `protean verify` exit `4`.                                                                                                                                                                                            |
| `aggregate_size_limit`  | int       | `5`      | Entity count above which an aggregate emits `AGGREGATE_TOO_LARGE`.                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `handler_breadth_limit` | int       | `5`      | Message-type count above which a handler emits `HANDLER_TOO_BROAD`.                                                                                                                                                                                                                                                                                                                                                                                                                           |
| `check_infra_imports`   | bool      | `false`  | When `true`, `protean check` AST-parses each resolvable domain element's source module (skipping elements with no file-backed module and imports guarded by `TYPE_CHECKING`, `try`/`except`, or a function body) and emits `INFRA_IMPORT_IN_DOMAIN` for any top-level import from `protean.adapters`. Off by default because it reads source files.                                                                                                                                           |
| `check_adapter_calls`   | bool      | `false`  | When `true`, `protean check` emits `ADAPTER_CALL_IN_DOMAIN` for a domain element calling into an adapter directly rather than through a port. Off by default because it reads source files.                                                                                                                                                                                                                                                                                                   |
| `command_verbs`         | list[str] | `[]`     | Extra verbs a command name may start with, added to Protean's built-in list for [`COMMAND_NOT_IMPERATIVE`](https://docs.proteanhq.com/dev/reference/fitness-functions/#command-not-imperative). Each entry must be a non-empty word of ASCII letters. Matching ignores case and still needs a CamelCase boundary after the verb, so `"void"` accepts `VoidInvoice` but not `Voidance`. A project verb accepts every command name that starts with it: `"order"` also accepts `OrderCreation`. |
| `rules`                 | list[str] | `[]`     | Dotted import paths to custom lint callables with the signature `(ir: dict) -> list[dict]`.                                                                                                                                                                                                                                                                                                                                                                                                   |
| `suppressions`          | table     | `{}`     | A `{CODE: N}` map that grandfathers the first `N` findings of each code, in a deterministic `(code, element, field, message)` order. Findings beyond `N` are still reported.                                                                                                                                                                                                                                                                                                                  |

`level` sets the CI failure floor without hiding findings; the `--level` CLI flag only filters what is displayed and never changes the exit code.

A bad value in `[lint]` (for example `level = 5`, `rules = 5`, `command_verbs = ["void-it"]` or `aggregate_size_limit = "5"`) is an error. `protean check` exits `2` and `protean verify` exits `4`. Building the IR raises `ConfigurationError` for the same values, except `level`: the IR builder does not read `level`.

The limits and the `check_*` flags need literal TOML integers and booleans. Env-var interpolation always yields a string, so `aggregate_size_limit = "${AGG_LIMIT|8}"` or `check_infra_imports = "${INFRA|true}"` is rejected as a bad value.

Individual elements can silence specific codes for themselves with the `suppress_checks` class keyword (for example `class Order(Aggregate, suppress_checks=["AGGREGATE_TOO_LARGE"])`), which takes precedence over the `[lint.suppressions]` allow-list.

### `observatory`

This section configures the Observatory's trace history.

```
[observatory]
trace_retention_days = 7   # days of trace history kept in Redis; 0 disables it
```

| Key                    | Type | Default | Description                                                                                                                                                                                                                                                                                             |
| ---------------------- | ---- | ------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `trace_retention_days` | int  | `7`     | Days of trace events kept in the `protean:traces` Redis Stream. `0` or a negative number turns persistence off; live broadcasting still works. The value goes through Python's `int()`, so `3.9` becomes 3. An `[observatory]` that is not a table, or a value `int()` cannot convert, falls back to 7. |

Read more in [Observability](https://docs.proteanhq.com/dev/reference/server/observability/#trace-persistence-and-retention).

### `[server.partitioning]`

Tunables for `sequential_by` partition ownership. Defaults suit most deployments; raise the lease TTL only if your handlers routinely pause longer than it.

```
[server.partitioning]
lease_ttl_ms = 15000              # how long an ownership lease survives without renewal
heartbeat_interval_seconds = 3.0  # how often the owner renews it
poll_interval_seconds = 0.25      # how long a partition worker waits between empty reads
reap_idle_ms = 3600000            # idle time before a cold partition is pruned
```

| Key                          | Type  | Default                                          | Purpose                                                                                                              |
| ---------------------------- | ----- | ------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------- |
| `lease_ttl_ms`               | int   | `15000`                                          | How long a partition's ownership lease survives without renewal. A worker that dies frees its partitions after this. |
| `heartbeat_interval_seconds` | float | `lease_ttl_ms / 5000` (`3.0` at the default TTL) | How often the owner renews the lease. Keep it well under `lease_ttl_ms`.                                             |
| `poll_interval_seconds`      | float | `0.25`                                           | How long a per-partition worker waits between reads when its partition is empty.                                     |
| `reap_idle_ms`               | int   | `3600000`                                        | How long a partition must be empty and idle before it is pruned from the index.                                      |

See [Sequential processing](https://docs.proteanhq.com/dev/reference/server/sequential-by/index.md) for the model these configure, and [ADR-0028](https://docs.proteanhq.com/dev/adr/0028-partition-per-key-sequential-processing/index.md) for why ownership is leased and fenced.

## Custom Attributes

Custom attributes can be defined in toml under the `[custom]` section (or `[tool.protean.custom]` if you are using the `pyproject.toml` file).

Custom attributes are also made available as domain attributes.

```
debug = true
testing = true

[custom]
FOO = "bar"
```

```
In [1]: domain = Domain()

In [2]: domain.config["custom"]["FOO"]
Out[2]: 'bar'

In [3]: domain.FOO
Out[3]: 'bar'
```

## Multiple Environments

Most applications need more than one configuration. At minimum, there should be separate configurations for production and for local development. The `toml` configuration file can hold configurations for different environments.

The current environment is gathered from an environment variable named `PROTEAN_ENV`.

The string specified in `PROTEAN_ENV` is used as a qualifier in the configuration.

```
[databases.default]
provider = "memory"

[staging.databases.default]
provider = "sqlite"
database_uri = "sqlite:///test.db"

[prod.databases.default]
provider = "postgresql"
database_uri = "postgresql://postgres:postgres@localhost:5432/postgres"
```

When `PROTEAN_ENV` is unset, Protean uses the base configuration and applies no overlay.

`PROTEAN_ENV` can name a setting whose default is not a table, such as [`testing`](#testing) or [`debug`](#debug). With `testing = true` and `PROTEAN_ENV=testing`, Protean reads the value as the setting and applies no overlay. A `[testing]` table applies as an overlay. Under any other name, a value that is not a table raises `ConfigurationError`.

Protean has a default configuration that uses the memory and inline providers. Configurations in the `toml` file override it, and an environment-specific configuration can override those further, as seen above. There are two environment specific settings above for databases - an `sqlite` db configuration for `staging` and a `postgresql` db configuration for `prod`.

### Testing Overlays

A common use of environment overlays is **dual-mode testing**, running the same test suite against in-memory adapters for speed and real infrastructure for confidence. A `[test]` overlay and a `[memory]` overlay hold the two setups. [Add a `[memory]` overlay](https://docs.proteanhq.com/dev/guides/testing/fixtures-and-patterns/#add-a-memory-overlay) has the complete file.

Protean's pytest plugin sets `PROTEAN_ENV` before pytest loads `conftest.py`, via the [`--protean-env` option](https://docs.proteanhq.com/dev/reference/testing/pytest-plugin/#cli-options). See the [Dual-Mode Testing](https://docs.proteanhq.com/dev/patterns/dual-mode-testing/index.md) pattern for the full approach.
