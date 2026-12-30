# Concepts

Why Protean works the way it does: the foundational ideas, the architectural
patterns it supports, the design decisions behind them, and Protean's
internals.

For factual lookup of specific options, see
[Reference](../reference/index.md).
For step-by-step instructions, see [Guides](../guides/index.md).

<div class="grid cards" markdown>

-   **:material-compass-outline: Philosophy & Principles**

    ---

    The convictions that guide every design decision in Protean.

    [:material-arrow-right-box: Philosophy](philosophy/index.md)

-   **:material-swap-horizontal: Comparisons**

    ---

    How Protean compares with FastAPI and SQLAlchemy, Django, the
    `eventsourcing` library, KurrentDB, Axon Framework and Marten.

    [:material-arrow-right-box: Comparisons](../overview/comparisons.md)

-   **:material-pillar: Foundations**

    ---

    Core DDD concepts: ubiquitous language, bounded contexts, identity,
    invariants, streams.

    [:material-arrow-right-box: Foundations](foundations/ubiquitous-language.md)

-   **:material-chart-timeline: Architecture Patterns**

    ---

    DDD, CQRS, and Event Sourcing as implemented in Protean.

    [:material-arrow-right-box: DDD](architecture/ddd.md)
    [:material-arrow-right-box: CQRS](architecture/cqrs.md)
    [:material-arrow-right-box: Event Sourcing](architecture/event-sourcing.md)

-   **:material-toy-brick-outline: Building Blocks**

    ---

    What each domain element is, its purpose, and its key characteristics.

    [:material-arrow-right-box: Building Blocks](building-blocks/index.md)

-   **:material-lightning-bolt-outline: Async Processing**

    ---

    The engine, subscriptions, outbox pattern, priority lanes, and stream
    categories.

    [:material-arrow-right-box: Async Processing](async-processing/index.md)

-   **:material-chart-line-variant: Observability**

    ---

    Wide events, query-oriented field design, correlation and trace
    context in logs, high-cardinality backends.

    [:material-arrow-right-box: Logging](observability/logging.md)

-   **:material-puzzle-outline: Ports & Adapters**

    ---

    How Protean separates domain logic from infrastructure through ports
    and adapters.

    [:material-arrow-right-box: Ports & Adapters](ports-and-adapters/index.md)

-   **:material-engine-outline: Internals**

    ---

    The field system, shadow fields, query system, and
    event sourcing mechanics.

    [:material-arrow-right-box: Internals](internals/index.md)

</div>
