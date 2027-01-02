# Configure for Production

DDD CQRS ES

Here is how to structure `domain.toml` for more than one environment, switch between in-memory and real adapters, and keep secrets in environment variables.

______________________________________________________________________

## Environment overlays

Protean uses the `PROTEAN_ENV` environment variable to select a configuration overlay. Overlays are TOML sections that deeply merge into the base configuration, overriding only the keys they specify.

```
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

```
# Development (base config, in-memory)
protean server --domain=my_domain

# Production
PROTEAN_ENV=production protean server --domain=my_domain

# Tests use PROTEAN_ENV=test automatically via Protean's pytest plugin,
# unless PROTEAN_ENV is already set in the shell
pytest
```

______________________________________________________________________

## Environment variable substitution

Keep connection strings and secrets out of the file. `${NAME}` in a string value reads the environment variable `NAME`:

```
[production.databases.default]
provider = "postgresql"
database_uri = "${DATABASE_URL}"
```

Protean refuses to start when `DATABASE_URL` is unset. See [Environment variables](https://docs.proteanhq.com/dev/reference/configuration/#environment-variables) for defaults and the other rules.

______________________________________________________________________

## Adapter selection

Each adapter reference page has the TOML for its providers and the options they take:

- [Database](https://docs.proteanhq.com/dev/reference/adapters/database/#configuration): Memory, PostgreSQL, SQLite, MySQL, MSSQL and Elasticsearch.
- [Broker](https://docs.proteanhq.com/dev/reference/adapters/broker/#configuration): Inline, Redis Streams and Redis Pub/Sub.
- [Event store](https://docs.proteanhq.com/dev/reference/adapters/eventstore/#configuration): Memory, Message DB and SQL.
- [Cache](https://docs.proteanhq.com/dev/reference/adapters/cache/#configuration): Memory and Redis.

[Choosing Adapters](https://docs.proteanhq.com/dev/guides/compose-a-domain/choosing-adapters/index.md) shows how to pick one for each port.

______________________________________________________________________

## Multiple databases

Register adapters under named keys to use different providers for different aggregates:

```
[databases.default]
provider = "postgresql"
database_uri = "${DATABASE_URL}"

[databases.analytics]
provider = "elasticsearch"
database_uri = { hosts = ["${ES_HOST|localhost}"] }
```

Then associate elements with specific databases in your domain:

```
class ProductSearch(Aggregate, database="analytics"): ...
```

______________________________________________________________________

## Dual-mode testing

A `[memory]` overlay lets the same test suite run against both in-memory and real adapters. See [Dual-Mode Testing](https://docs.proteanhq.com/dev/guides/testing/fixtures-and-patterns/#dual-mode-testing) for the overlay, the commands and the CI configuration.

`--protean-env` replaces a `PROTEAN_ENV` already set in your shell. Without the option, the shell's value applies, as the [plugin reference](https://docs.proteanhq.com/dev/reference/testing/pytest-plugin/#cli-options) describes.

______________________________________________________________________

## Production checklist

- [ ] Set `PROTEAN_ENV=production` in your deployment environment
- [ ] Configure real database, broker, event store, and cache providers
- [ ] Use environment variables for all connection strings and secrets
- [ ] Set `event_processing = "async"` and `command_processing = "async"`
- [ ] Create and change tables with schema migrations, as [Run Schema Migrations](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-migrations/index.md) shows. `protean db setup` never changes a table that exists. Elasticsearch has no migrations. `protean db setup` creates its indexes, but it acts on every provider, so run it only after `protean db upgrade` has run for every SQL provider.
- [ ] Configure server subscription type and worker count

For deployment patterns, see [Production Deployment](https://docs.proteanhq.com/dev/guides/server/production-deployment/index.md).

______________________________________________________________________

See also

- [Configuration Reference](https://docs.proteanhq.com/dev/reference/configuration/index.md): Full list of all configuration parameters.
- [Adapters Reference](https://docs.proteanhq.com/dev/reference/adapters/index.md): Provider-specific options and capabilities.
- [Server Configuration](https://docs.proteanhq.com/dev/reference/server/configuration/index.md): Subscription profiles and handler settings.
