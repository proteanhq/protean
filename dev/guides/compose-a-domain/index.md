# Set Up the Domain

DDD CQRS ES

The `Domain` is the central composition root of a Protean application. It registers domain elements, loads configuration, and initializes and shuts down adapters. Every Protean project starts by creating a `Domain` instance.

## Creating a Domain

The simplest way to create a domain:

```
from protean import Domain

domain = Domain()
```

Protean auto-detects the root path from the caller's file location. It searches for configuration in that folder and its two parent folders, and in each folder takes the first of `.domain.toml`, `domain.toml` and `pyproject.toml` that exists. See [`root_path`](https://docs.proteanhq.com/dev/reference/domain-elements/domain-constructor/#root_path) for how Protean picks the root path.

For named domains or explicit configuration:

```
# fragment
domain = Domain(
    name="ecommerce",
    config={
        "databases": {
            "default": {
                "provider": "postgresql",
                "database_uri": "postgresql://localhost/ecommerce",
            }
        }
    },
)
```

For the full list of constructor parameters, see [Domain Constructor Reference](https://docs.proteanhq.com/dev/reference/domain-elements/domain-constructor/index.md). For configuration options, see [Configuration](https://docs.proteanhq.com/dev/reference/configuration/index.md).

## Guides in this section

### [Register Elements](https://docs.proteanhq.com/dev/guides/compose-a-domain/register-elements/index.md)

Declare domain elements as class statements, and register them by folder or with `register()`.

### [Initialize Domain](https://docs.proteanhq.com/dev/guides/compose-a-domain/initialize-domain/index.md)

Call `domain.init()` to resolve references, validate the domain, and connect adapters.

### [Activate Domain](https://docs.proteanhq.com/dev/guides/compose-a-domain/activate-domain/index.md)

Push a domain context to make `current_domain` and the `g` object available.

### [When to Compose](https://docs.proteanhq.com/dev/guides/compose-a-domain/when-to-compose/index.md)

When to call `domain.init()` and push the context in FastAPI, Flask, scripts, and the Protean server.

### [Configure for Production](https://docs.proteanhq.com/dev/guides/compose-a-domain/production-configuration/index.md)

Environment overlays, environment variable substitution, adapter selection, and dual-mode testing configuration.

### [Run Schema Migrations](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-migrations/index.md)

Change tables with migrations from the dev box, through CI, to production.

### [Choosing Adapters](https://docs.proteanhq.com/dev/guides/compose-a-domain/choosing-adapters/index.md)

Decide which database, broker, event store, and cache to use for each workload. Compares the built-in options by use case and trade-offs.

### [Inspecting the IR](https://docs.proteanhq.com/dev/guides/compose-a-domain/inspecting-the-ir/index.md)

Generate and explore the domain's Intermediate Representation.

### [Schema Generation](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-generation/index.md)

Generate JSON Schema files for domain elements.

## Related

- [Domain Constructor Reference](https://docs.proteanhq.com/dev/reference/domain-elements/domain-constructor/index.md): Full parameter documentation.
- [Element Bases](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/index.md): The base of each element kind and its class keywords.
- [Object Model](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/index.md): Common structure and traits shared by all domain elements.
- [Compatibility Checking](https://docs.proteanhq.com/dev/guides/compatibility-checking/index.md): Detect breaking changes with IR diffing, hooks, and CI.
