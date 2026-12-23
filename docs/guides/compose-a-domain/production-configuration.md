# Configure for Production

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to structure `domain.toml` for more than one environment, switch
between in-memory and real adapters, and keep secrets in environment
variables.

---

## Environment overlays

Protean uses the `PROTEAN_ENV` environment variable to select a
configuration overlay. Overlays are TOML sections that deeply merge
into the base configuration, overriding only the keys they specify.

```toml
# domain.toml

# Base configuration (recommended development overrides)
# Framework defaults are event_processing="async", command_processing="async"
event_processing = "sync"
command_processing = "sync"

[databases.default]
provider = "memory"

[brokers.default]
provider = "inline"

[event_store]
provider = "memory"

# --- Production overlay: PROTEAN_ENV=production ---
[production]
event_processing = "async"
command_processing = "async"

[production.databases.default]
provider = "postgresql"
database_uri = "${DATABASE_URL}"

[production.brokers.default]
provider = "redis"
URI = "${REDIS_URL}"

[production.event_store]
provider = "message_db"
database_uri = "${MESSAGE_DB_URL}"

# --- Test overlay: PROTEAN_ENV=test (pytest default) ---
[test]
event_processing = "sync"
command_processing = "sync"
```

Run with a specific environment:

```bash
# Development (base config, in-memory)
protean server --domain=my_domain

# Production
PROTEAN_ENV=production protean server --domain=my_domain

# Tests use PROTEAN_ENV=test automatically via Protean's pytest plugin,
# unless PROTEAN_ENV is already set in the shell
pytest
```

---

## Environment variable substitution

Use `${VAR_NAME}` syntax in TOML values. Provide a default with
Keep connection strings and secrets out of the file. `${NAME}` in a string value
reads the environment variable `NAME`:

```toml
[production.databases.default]
provider = "postgresql"
database_uri = "${DATABASE_URL}"
```

Protean refuses to start when `DATABASE_URL` is unset. See
[Environment variables](../../reference/configuration/index.md#environment-variables)
for defaults and the other rules.

---

## Adapter selection

Each adapter reference page has the TOML for its providers and the options they
take:

- [Database](../../reference/adapters/database/index.md#configuration): Memory,
  PostgreSQL, SQLite, MySQL, MSSQL and Elasticsearch.
- [Broker](../../reference/adapters/broker/index.md#configuration): Inline, Redis
  Streams and Redis Pub/Sub.
- [Event store](../../reference/adapters/eventstore/index.md#configuration):
  Memory, Message DB and SQL.
- [Cache](../../reference/adapters/cache/index.md#configuration): Memory and
  Redis.

[Choose Adapters](choosing-adapters.md) compares the providers.

---

## Multiple databases

Register adapters under named keys to use different providers for
different aggregates:

```toml
--8<-- "guides/compose-a-domain/production-configuration/multiple_databases.toml"
```

Then associate elements with specific databases in your domain:

```python
--8<-- "guides/compose-a-domain/production-configuration/001/domain.py:aggregate"
```

---

## Dual-mode testing

A `[memory]` overlay lets the same test suite run against both in-memory and
real adapters. See [Dual-Mode Testing](../../patterns/dual-mode-testing.md) for
the overlay, the commands and the CI configuration.

The plugin sets `PROTEAN_ENV` only when it is unset, so a value already set in
your shell wins over `--protean-env` and over its `test` default. Run
`unset PROTEAN_ENV` before `pytest --protean-env`.

---

## Production checklist

- [ ] Set `PROTEAN_ENV=production` in your deployment environment
- [ ] Configure real database, broker, event store, and cache providers
- [ ] Use environment variables for all connection strings and secrets
- [ ] Set `event_processing = "async"` and `command_processing = "async"`
- [ ] Create and change tables with schema migrations, as
      [Run Schema Migrations](schema-migrations.md) shows.
      `protean db setup` never changes a table that exists.
      Elasticsearch has no migrations. `protean db setup` creates its
      indexes, but it acts on every provider, so run it only after
      `protean db upgrade` has run for every SQL provider.
- [ ] Configure server subscription type and worker count

For deployment patterns, see
[Production Deployment](../server/production-deployment.md).

---

!!! seealso "See also"
    - [Configuration Reference](../../reference/configuration/index.md):
      Full list of all configuration parameters.
    - [Adapters Reference](../../reference/adapters/index.md):
      Provider-specific options and capabilities.
    - [Server Configuration](../../reference/server/configuration.md):
      Subscription profiles and handler settings.
