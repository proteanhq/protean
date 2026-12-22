# Set Up the Domain

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

The `Domain` is the central composition root of a Protean application. It
registers domain elements, loads configuration, and initializes and shuts down
adapters. Every Protean project starts by creating a `Domain` instance.

## Creating a Domain

The simplest way to create a domain:

```python
--8<-- "guides/compose-a-domain/index/001/domain.py:create"
```

Protean auto-detects the root path from the caller's file location. It
searches for configuration in that folder and its two parent folders, and in
each folder takes the first of `.domain.toml`, `domain.toml` and
`pyproject.toml` that exists. See
[`root_path`](../../reference/domain-elements/domain-constructor.md#root_path)
for how Protean picks the root path.

For named domains or explicit configuration:

```python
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

For the full list of constructor parameters, see
[Domain Constructor Reference](../../reference/domain-elements/domain-constructor.md).
For configuration options, see
[Configuration](../../reference/configuration/index.md).

## Guides in this section

### [Register Elements](./register-elements.md)

Declare domain elements as class statements, and register them by folder or with `register()`.

### [Initialize Domain](./initialize-domain.md)

Call `domain.init()` to resolve references, validate the domain, and
connect adapters.

### [Activate Domain](./activate-domain.md)

Push a domain context to make `current_domain` and the `g` object available.

### [When to Compose](./when-to-compose.md)

When to call `domain.init()` and push the context in FastAPI, Flask,
scripts, and the Protean server.

### [Configure for Production](./production-configuration.md)

Environment overlays, environment variable substitution, adapter
selection, and dual-mode testing configuration.

### [Run Schema Migrations](./schema-migrations.md)

Change tables with migrations from the dev box, through CI, to production.

### [Choosing Adapters](./choosing-adapters.md)

Decide which database, broker, event store, and cache to use for each
workload. Compares the built-in options by use case and trade-offs.

### [Inspecting the IR](./inspecting-the-ir.md)

Generate and explore the domain's Intermediate Representation.

### [Schema Generation](./schema-generation.md)

Generate JSON Schema files for domain elements.

## Related

- [Domain Constructor Reference](../../reference/domain-elements/domain-constructor.md):
  Full parameter documentation.
- [Element Bases](../../reference/domain-elements/element-bases.md):
  The base of each element kind and its class keywords.
- [Object Model](../../reference/domain-elements/object-model.md):
  Common structure and traits shared by all domain elements.
- [Compatibility Checking](../compatibility-checking.md):
  Detect breaking changes with IR diffing, hooks, and CI.
