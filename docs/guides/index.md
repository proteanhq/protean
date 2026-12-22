# Guides

Goal-oriented guides for building applications with Protean. Each guide
covers a specific task with practical code examples.

If you haven't already, start with [Hello, Protean!](./getting-started/hello.md)
for a short first example. Then work through the
[Tutorial](./getting-started/tutorial/index.md) to build a complete application
from scratch. These guides cover each topic in more detail and serve as a
reference you'll return to as your application grows.

## Choose Your Path

Protean supports three architectural approaches: **DDD**, **CQRS**, and **Event
Sourcing**. They share one domain model and differ in how requests reach an
aggregate and how each aggregate stores its state. If you are new to Protean,
start with an aggregate, then add commands and handlers, as the quickstart and
the tutorial do.

[:material-arrow-right-box: Compare pathways and choose](./pathways/index.md){ .md-button }

## Browse by Topic

<div class="grid cards" markdown>

-   **:material-shape-outline: Define Your Domain**

    ---

    Model your business concepts with aggregates, entities, value objects,
    and rich behavior.

    [:material-arrow-right-box: Set Up the Domain](./compose-a-domain/index.md)
    [:material-arrow-right-box: Define Domain Elements](./domain-definition/index.md)
    [:material-arrow-right-box: Add Rules and Behavior](./domain-behavior/index.md)

-   **:material-cog-outline: Change State**

    ---

    Process state changes through application services, commands, and
    command handlers. Persist and retrieve aggregates.

    [:material-arrow-right-box: Change State](./change-state/index.md)

-   **:material-broadcast: React to Changes**

    ---

    Respond to state changes with event handlers, projections, process
    managers, and subscribers.

    [:material-arrow-right-box: React to Changes](./consume-state/index.md)

    *See also:* [Evolving Events Over Time](./evolving-events.md)

-   **:material-server-outline: Run in Production**

    ---

    Run the async processing server and integrate with FastAPI.

    [:material-arrow-right-box: Run the Server](./server/index.md)
    [:material-arrow-right-box: FastAPI](./fastapi/index.md)
    [:material-arrow-right-box: Observability](./observability/correlation-and-causation.md)

    *See also:* [Configuration](../reference/configuration/index.md)
    [CLI](../reference/cli/index.md)
    [Adapters](../reference/adapters/index.md)

-   **:material-test-tube: Test Your Application**

    ---

    Strategies for testing every layer of your application.

    [:material-arrow-right-box: Testing](./testing/index.md)

-   **:material-power-plug-outline: Write an Adapter**

    ---

    Add an adapter for a new event store, cache or broker to Protean itself.

    [:material-arrow-right-box: Write an Adapter](./write-an-adapter/index.md)
    [:material-arrow-right-box: Event-Store Adapter](./write-an-adapter/event-store.md)
    [:material-arrow-right-box: Cache Adapter](./write-an-adapter/cache.md)
    [:material-arrow-right-box: Broker Adapter](./write-an-adapter/broker.md)
    [:material-arrow-right-box: Database Adapter](./write-an-adapter/database.md)

</div>

## Reference Application

Want to see a complete application instead of isolated snippets?

- [Reference application](https://github.com/proteanhq/protean/tree/main/examples/reference_app):
  the blog domain from the [Quickstart](./getting-started/quickstart.md), running
  behind a FastAPI app.
- [ShopStream](https://github.com/proteanhq/shopstream): a larger, multi-context
  example built with Protean.

## How Do I...?

For the full task index, see [How Do I...?](../how-do-i.md).
