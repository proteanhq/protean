Protean

# Domain-Driven Design in Python

Protean is an opinionated Python framework for building event-driven applications with Domain-Driven Design. You declare aggregates, commands, events and handlers as Python classes. Protean checks your business rules on every change. The same code runs on in-memory adapters or on the [production adapters](https://docs.proteanhq.com/dev/reference/adapters/index.md) for databases, brokers, caches and event stores.

Each aggregate can use CQRS or event sourcing on its own, so you add them where you need them.

[Quickstart](https://docs.proteanhq.com/dev/guides/getting-started/quickstart/index.md) [Why Protean?](https://docs.proteanhq.com/dev/why-protean/index.md) [How Do I...?](https://docs.proteanhq.com/dev/how-do-i/index.md)

______________________________________________________________________

## Example

A blog `Post` aggregate publishes itself and raises an event. A command handler receives the `PublishPost` command, creates the post and saves it.

```
from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    current_domain,
    handle,
)
from protean.fields import Identifier, String, Text

domain = Domain()  # (1)!


class Post(Aggregate):  # (2)!
    title: String(max_length=100, required=True)
    body: Text(required=True)
    status: String(max_length=20, default="DRAFT")

    def publish(self):
        self.status = "PUBLISHED"
        self.raise_(PostPublished(post_id=self.id, title=self.title))  # (3)!


class PostPublished(Event, part_of=Post):  # (4)!
    post_id: Identifier(required=True)
    title: String(required=True)


class PublishPost(Command, part_of=Post):  # (5)!
    title: String(max_length=100, required=True)
    body: Text(required=True)


class PostCommandHandler(CommandHandler, part_of=Post):  # (6)!
    @handle(PublishPost)
    def publish_post(self, command: PublishPost):
        post = Post(title=command.title, body=command.body)
        post.publish()
        current_domain.repository_for(Post).add(post)  # (7)!
        return post.id
```

1. **Domain**: Registers every element and connects each handler to the messages it handles.
1. **Aggregate**: Holds the fields and the business rules of a post.
1. **Raising an event**: `raise_()` records a domain event for the rest of the system.
1. **Event**: An immutable record that a post was published.
1. **Command**: A request to publish a post, with the data the handler needs.
1. **Command handler**: Receives the command, creates the aggregate and saves it.
1. **Repository**: Adds and loads aggregates on whichever database the domain is configured with.

The [quickstart](https://docs.proteanhq.com/dev/guides/getting-started/quickstart/index.md) builds this domain, adds an event handler and a read-optimized projection, and runs it in memory.

______________________________________________________________________

## Where to start

- **New to Protean**

  ______________________________________________________________________

  1. [Install Protean](https://docs.proteanhq.com/dev/guides/getting-started/installation/index.md).
  1. Save and load a first aggregate in [Hello, Protean!](https://docs.proteanhq.com/dev/guides/getting-started/hello/index.md).
  1. Build a domain with commands and handlers in the [quickstart](https://docs.proteanhq.com/dev/guides/getting-started/quickstart/index.md).
  1. Work through the [Bookshelf tutorial](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/index.md).

- **Coming from another framework**

  ______________________________________________________________________

  [Comparisons](https://docs.proteanhq.com/dev/concepts/comparisons/index.md) sets Protean beside FastAPI with SQLAlchemy, the `eventsourcing` library, Axon and Marten. [Choose a path](https://docs.proteanhq.com/dev/guides/pathways/index.md) lists the Protean elements that Domain-Driven Design, CQRS and event sourcing each use.

- **Using an AI assistant**

  ______________________________________________________________________

  Run [`protean dx install`](https://docs.proteanhq.com/dev/reference/cli/project/dx/index.md) in your project. It writes the instruction files your assistant reads and registers Protean's MCP server. [Giving an agent domain context](https://docs.proteanhq.com/dev/guides/giving-agents-domain-context/index.md) shows how the assistant reads your domain through that server. The documentation is also published as [`llms.txt`](https://docs.proteanhq.com/llms.txt) and [`llms-full.txt`](https://docs.proteanhq.com/llms-full.txt).

______________________________________________________________________

## Is Protean ready for my project?

Protean is under the [Apache License 2.0](https://github.com/proteanhq/protean/blob/main/LICENSE). It is pre-1.0 and has one maintainer.

A deprecated Stable API keeps working, with a warning, for at least two minor releases: an API deprecated in 0.N still works in 0.N+1 and is removed in 0.N+2 at the earliest. The warning names the release that removes it. A security fix may remove an API sooner. Before 1.0, a minor release may also change a Stable API without a deprecation period, and its migration guide lists each change. The [versioning policy](https://docs.proteanhq.com/dev/reference/versioning-policy/index.md) states the full contract. The [stable surface](https://docs.proteanhq.com/dev/reference/stable-surface/index.md) lists the names it covers.

The [applicability charter](https://docs.proteanhq.com/dev/reference/applicability/index.md) describes the systems Protean is built for and the systems it does not suit.

______________________________________________________________________

## Quality

- **20,000+ tests**

  ______________________________________________________________________

  About three lines of test per line of code. Every pull request runs PostgreSQL, Redis and each adapter it touches. Every merge to `main` runs every [CI backing service](https://docs.proteanhq.com/dev/community/quality/#at-a-glance).

- **Zero lint violations**

  ______________________________________________________________________

  Clean Ruff linting and formatting, enforced on every commit through pre-commit hooks.

- **A-grade maintainability**

  ______________________________________________________________________

  95% of source files score in the highest maintainability tier, at an average cyclomatic complexity of 3.38.

- **Adapters**

  ______________________________________________________________________

  Databases, message brokers, event stores and caches, each tested on every supported Python version. The [adapters reference](https://docs.proteanhq.com/dev/reference/adapters/index.md) lists them.

[Full quality report](https://docs.proteanhq.com/dev/community/quality/index.md)

______________________________________________________________________

## Documentation map

- [Getting started](https://docs.proteanhq.com/dev/guides/getting-started/installation/index.md): Installation, [Hello, Protean!](https://docs.proteanhq.com/dev/guides/getting-started/hello/index.md), the [quickstart](https://docs.proteanhq.com/dev/guides/getting-started/quickstart/index.md), the [Bookshelf tutorial](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/index.md), and the [Fidelis tutorial](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/index.md), which builds an event-sourced banking ledger.
- [Guides](https://docs.proteanhq.com/dev/guides/index.md): How to define a domain, add business rules, change state through commands and handlers, react to events, and run in production.
- [How Do I...?](https://docs.proteanhq.com/dev/how-do-i/index.md): A task index that links each task to its guide.
- [Testing](https://docs.proteanhq.com/dev/guides/testing/index.md): Pytest fixtures, from in-memory domain model tests to integration tests against real databases.
- [Concepts](https://docs.proteanhq.com/dev/concepts/index.md): The [philosophy](https://docs.proteanhq.com/dev/concepts/philosophy/index.md), Domain-Driven Design, CQRS, event sourcing, and the building blocks Protean is made of.
- [Patterns & recipes](https://docs.proteanhq.com/dev/patterns/index.md): Recurring designs and their trade-offs, such as aggregate sizing, idempotent handlers and event versioning.
- [Reference](https://docs.proteanhq.com/dev/reference/index.md): [Configuration](https://docs.proteanhq.com/dev/reference/configuration/index.md) in `domain.toml`, [adapters](https://docs.proteanhq.com/dev/reference/adapters/index.md), the [server](https://docs.proteanhq.com/dev/reference/server/index.md), the [CLI](https://docs.proteanhq.com/dev/reference/cli/index.md) and fields.
- [Migration guides](https://docs.proteanhq.com/dev/reference/migration/index.md): The required changes and behaviour differences in each release.
- [Glossary](https://docs.proteanhq.com/dev/glossary/index.md): The terms these pages use.
- [Contents](https://docs.proteanhq.com/dev/contents/index.md): Every page, with a one-line description.
- [Community](https://docs.proteanhq.com/dev/community/index.md): Where to ask questions, report a problem, or contribute.
