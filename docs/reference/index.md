# Reference

The reference section provides factual, lookup-oriented documentation for
Protean's machinery. Use it to find specific configuration options, field
types, CLI commands, adapter settings, and API details.

For an explanation of *why* Protean works as it does, see
[Concepts](../concepts/index.md). For step-by-step *how-to* instructions, see
[Guides](../guides/index.md).

<div class="grid cards" markdown>

-   **:material-code-tags: Domain Elements**

    ---

    Element bases, class keywords, meta attributes, reflection API, identity
    configuration.

    [:material-arrow-right-box: Element Bases](domain-elements/element-bases.md)
    [:material-arrow-right-box: Object Model](domain-elements/object-model.md)
    [:material-arrow-right-box: Identity](domain-elements/identity.md)

-   **:material-form-textbox: Fields**

    ---

    All field types, arguments, and definition styles.

    [:material-arrow-right-box: Fields](fields/index.md)

-   **:material-cog: Configuration**

    ---

    `domain.toml` parameters, environment overlays, adapter configuration.

    [:material-arrow-right-box: Configuration](configuration/index.md)

-   **:material-file-document-outline: Logging**

    ---

    `[logging]` config schema, CLI flags, framework logger catalog, wide
    event field schemas, redaction, trace-context fields.

    [:material-arrow-right-box: Logging](logging.md)

-   **:material-console: CLI**

    ---

    All `protean` CLI commands and their options.

    [:material-arrow-right-box: CLI Commands](cli/index.md)

-   **:material-server: Server**

    ---

    Subscription types, profiles, multi-worker mode, observability.

    [:material-arrow-right-box: Subscription Types](server/subscription-types.md)
    [:material-arrow-right-box: Configuration](server/configuration.md)
    [:material-arrow-right-box: Multi-Worker](server/supervisor.md)
    [:material-arrow-right-box: Observability](server/observability.md)

-   **:material-alert-circle: Exceptions**

    ---

    Every public exception, what raises it, and what to do about it.

    [:material-arrow-right-box: Exceptions](exceptions.md)

-   **:material-puzzle: Adapters**

    ---

    Database, broker, cache, and event store adapter configuration.

    [:material-arrow-right-box: Adapters](adapters/index.md)

-   **:material-language-python: Type Checking**

    ---

    What pyright and mypy check, and the optional mypy plugin.

    [:material-arrow-right-box: Type Checking](type-checking/index.md)

-   **:material-test-tube: Testing**

    ---

    Pytest plugin, `--protean-env` option, and test fixtures.

    [:material-arrow-right-box: Pytest Plugin](testing/pytest-plugin.md)

-   **:material-code-json: IR Specification**

    ---

    Every key of the Intermediate Representation (IR) document, the rules for
    tools that read it, and its JSON Schema.

    [:material-arrow-right-box: IR Specification](ir-specification.md)

-   **:material-swap-horizontal: Migration**

    ---

    Version migration guides.

    [:material-arrow-right-box: Migration guides](../guides/migration/index.md)

-   **:material-api: Python API Reference**

    ---

    Auto-generated class signatures, method parameters, and return types
    from source code.

    [:material-arrow-right-box: API Reference](api/index.md)

-   **:material-map-marker-check: Applicability Charter**

    ---

    Which systems Protean fits and which it does not. Each case states the
    reason.

    [:material-arrow-right-box: Applicability Charter](../overview/applicability.md)

-   **:material-shield-check: Guarantees**

    ---

    Per-port, per-adapter ordering, delivery, consistency, and isolation. This
    is the contract the conformance tests check against.

    [:material-arrow-right-box: Guarantees](guarantees.md)

-   **:material-tag-outline: Versioning Policy**

    ---

    What a version number promises, and how to enforce it in your own CI.

    [:material-arrow-right-box: Versioning Policy](versioning-policy.md)

-   **:material-format-list-checks: Stable Surface**

    ---

    Which names the compatibility contract covers: Stable, Provisional, or
    Internal.

    [:material-arrow-right-box: Stable Surface](stable-surface.md)

-   **:material-security: Security Considerations**

    ---

    Protean's security posture: input handling, field sanitization defaults,
    persistence, secrets in configuration, the network services it ships, and
    what is left to the operator.

    [:material-arrow-right-box: Security Considerations](../overview/security.md)

</div>
