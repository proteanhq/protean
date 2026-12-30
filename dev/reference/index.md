# Reference

The reference section provides factual, lookup-oriented documentation for Protean's machinery. Use it to find specific configuration options, field types, CLI commands, adapter settings, and API details.

For an explanation of *why* Protean works as it does, see [Concepts](https://docs.proteanhq.com/dev/concepts/index.md). For step-by-step *how-to* instructions, see [Guides](https://docs.proteanhq.com/dev/guides/index.md).

- **Domain Elements**

  ______________________________________________________________________

  Element bases, class keywords, meta attributes, reflection API, identity configuration.

  [Element Bases](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/index.md) [Object Model](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/index.md) [Identity](https://docs.proteanhq.com/dev/reference/domain-elements/identity/index.md)

- **Fields**

  ______________________________________________________________________

  All field types, arguments, and definition styles.

  [Fields](https://docs.proteanhq.com/dev/reference/fields/index.md)

- **Configuration**

  ______________________________________________________________________

  `domain.toml` parameters, environment overlays, adapter configuration.

  [Configuration](https://docs.proteanhq.com/dev/reference/configuration/index.md)

- **Logging**

  ______________________________________________________________________

  `[logging]` config schema, CLI flags, framework logger catalog, wide event field schemas, redaction, trace-context fields.

  [Logging](https://docs.proteanhq.com/dev/reference/logging/index.md)

- **CLI**

  ______________________________________________________________________

  All `protean` CLI commands and their options.

  [CLI Commands](https://docs.proteanhq.com/dev/reference/cli/index.md)

- **Server**

  ______________________________________________________________________

  Subscription types, profiles, multi-worker mode, observability.

  [Subscription Types](https://docs.proteanhq.com/dev/reference/server/subscription-types/index.md) [Configuration](https://docs.proteanhq.com/dev/reference/server/configuration/index.md) [Multi-Worker](https://docs.proteanhq.com/dev/reference/server/supervisor/index.md) [Observability](https://docs.proteanhq.com/dev/reference/server/observability/index.md)

- **Exceptions**

  ______________________________________________________________________

  Every public exception, what raises it, and what to do about it.

  [Exceptions](https://docs.proteanhq.com/dev/reference/exceptions/index.md)

- **Adapters**

  ______________________________________________________________________

  Database, broker, cache, and event store adapter configuration.

  [Adapters](https://docs.proteanhq.com/dev/reference/adapters/index.md)

- **Type Checking**

  ______________________________________________________________________

  What pyright and mypy check, and the optional mypy plugin.

  [Type Checking](https://docs.proteanhq.com/dev/reference/type-checking/index.md)

- **Testing**

  ______________________________________________________________________

  Pytest plugin, `--protean-env` option, and test fixtures.

  [Pytest Plugin](https://docs.proteanhq.com/dev/reference/testing/pytest-plugin/index.md)

- **IR Specification**

  ______________________________________________________________________

  Every key of the Intermediate Representation (IR) document, the rules for tools that read it, and its JSON Schema.

  [IR Specification](https://docs.proteanhq.com/dev/reference/ir-specification/index.md)

- **Migration**

  ______________________________________________________________________

  Version migration guides.

  [Migration guides](https://docs.proteanhq.com/dev/guides/migration/index.md)

- **Python API Reference**

  ______________________________________________________________________

  Auto-generated class signatures, method parameters, and return types from source code.

  [API Reference](https://docs.proteanhq.com/dev/reference/api/index.md)

- **Applicability Charter**

  ______________________________________________________________________

  Which systems Protean fits and which it does not. Each case states the reason.

  [Applicability Charter](https://docs.proteanhq.com/dev/overview/applicability/index.md)

- **Guarantees**

  ______________________________________________________________________

  Per-port, per-adapter ordering, delivery, consistency, and isolation. This is the contract the conformance tests check against.

  [Guarantees](https://docs.proteanhq.com/dev/reference/guarantees/index.md)

- **Versioning Policy**

  ______________________________________________________________________

  What a version number promises, and how to enforce it in your own CI.

  [Versioning Policy](https://docs.proteanhq.com/dev/reference/versioning-policy/index.md)

- **Stable Surface**

  ______________________________________________________________________

  Which names the compatibility contract covers: Stable, Provisional, or Internal.

  [Stable Surface](https://docs.proteanhq.com/dev/reference/stable-surface/index.md)

- **Security Considerations**

  ______________________________________________________________________

  Protean's security posture: input handling, field sanitization defaults, persistence, secrets in configuration, the network services it ships, and what is left to the operator.

  [Security Considerations](https://docs.proteanhq.com/dev/overview/security/index.md)
