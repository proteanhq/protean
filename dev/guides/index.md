# Guides

Goal-oriented guides for building applications with Protean. Each guide covers a specific task with practical code examples.

If you haven't already, start with [Hello, Protean!](https://docs.proteanhq.com/dev/guides/getting-started/hello/index.md) for a short first example. Then work through the [Tutorial](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/index.md) to build a complete application from scratch. These guides cover each topic in more detail and serve as a reference you'll return to as your application grows.

## Choose Your Path

Protean supports three architectural approaches: **DDD**, **CQRS**, and **Event Sourcing**. They share one domain model and differ in how requests reach an aggregate and how each aggregate stores its state. If you are new to Protean, start with an aggregate, then add commands and handlers, as the quickstart and the tutorial do.

[Compare pathways and choose](https://docs.proteanhq.com/dev/guides/pathways/index.md)

## Browse by Topic

- **Define Your Domain**

  ______________________________________________________________________

  Model your business concepts with aggregates, entities, value objects, and rich behavior.

  [Set Up the Domain](https://docs.proteanhq.com/dev/guides/compose-a-domain/index.md) [Define Domain Elements](https://docs.proteanhq.com/dev/guides/domain-definition/index.md) [Add Rules and Behavior](https://docs.proteanhq.com/dev/guides/domain-behavior/index.md)

- **Change State**

  ______________________________________________________________________

  Process state changes through application services, commands, and command handlers. Persist and retrieve aggregates.

  [Change State](https://docs.proteanhq.com/dev/guides/change-state/index.md)

- **React to Changes**

  ______________________________________________________________________

  Respond to state changes with event handlers, projections, process managers, and subscribers.

  [React to Changes](https://docs.proteanhq.com/dev/guides/consume-state/index.md)

  *See also:* [Evolving Events Over Time](https://docs.proteanhq.com/dev/guides/evolving-events/index.md)

- **Run in Production**

  ______________________________________________________________________

  Run the async processing server and integrate with FastAPI.

  [Run the Server](https://docs.proteanhq.com/dev/guides/server/index.md) [FastAPI](https://docs.proteanhq.com/dev/guides/fastapi/index.md) [Observability](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md)

  *See also:* [Configuration](https://docs.proteanhq.com/dev/reference/configuration/index.md) [CLI](https://docs.proteanhq.com/dev/reference/cli/index.md) [Adapters](https://docs.proteanhq.com/dev/reference/adapters/index.md)

- **Test Your Application**

  ______________________________________________________________________

  Strategies for testing every layer of your application.

  [Testing](https://docs.proteanhq.com/dev/guides/testing/index.md)

- **Write an Adapter**

  ______________________________________________________________________

  Add an adapter for a new event store, cache or broker to Protean itself.

  [Write an Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/index.md) [Event-Store Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/event-store/index.md) [Cache Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/cache/index.md) [Broker Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/broker/index.md) [Database Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/database/index.md)

## Reference Application

Want to see a complete application instead of isolated snippets?

- [Reference application](https://github.com/proteanhq/protean/tree/main/examples/reference_app): the blog domain from the [Quickstart](https://docs.proteanhq.com/dev/guides/getting-started/quickstart/index.md), running behind a FastAPI app.
- [ShopStream](https://github.com/proteanhq/shopstream): a larger, multi-context example built with Protean.

## How Do I...?

For the full task index, see [How Do I...?](https://docs.proteanhq.com/dev/how-do-i/index.md).
