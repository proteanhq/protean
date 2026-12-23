---
description: "Protean is an opinionated Python framework for building event-driven applications with Domain-Driven Design. You declare aggregates, commands, events and handlers as Python classes and run them on in-memory or production adapters."
---

<div class="pt-home-brand">
  <img class="pt-home-brand__mark pt-home-brand__mark--light" src="./assets/protean-mark-light.svg" alt="Protean" width="48" height="48">
  <img class="pt-home-brand__mark pt-home-brand__mark--dark" src="./assets/protean-mark-dark.svg" alt="" width="48" height="48" aria-hidden="true">
  <span class="pt-home-brand__word">Protean</span>
</div>

# Domain-Driven Design in Python

Protean is an opinionated Python framework for building event-driven
applications with Domain-Driven Design. You declare aggregates, commands,
events and handlers as Python classes. Protean checks your business rules on
every change. The same code runs on in-memory adapters or on the
[production adapters](./reference/adapters/index.md) for databases, brokers,
caches and event stores.

Each aggregate can use CQRS or event sourcing on its own, so you add them
where you need them.

[Quickstart](./guides/getting-started/quickstart.md){ .md-button .md-button--primary }
[Why Protean?](./why-protean.md){ .md-button }
[How Do I...?](./how-do-i.md){ .md-button }

[![Python](https://img.shields.io/pypi/pyversions/protean?label=Python)](https://github.com/proteanhq/protean/)
[![Release](https://img.shields.io/pypi/v/protean?label=Release)](https://pypi.org/project/protean/)
[![Build Status](https://github.com/proteanhq/protean/actions/workflows/ci.yml/badge.svg)](https://github.com/proteanhq/protean/actions/workflows/ci.yml)
[![Coverage](https://codecov.io/gh/proteanhq/protean/graph/badge.svg?token=0sFuFdLBOx)](https://codecov.io/gh/proteanhq/protean)
[![Tests](https://img.shields.io/badge/tests-20%2C000%2B-brightgreen)](community/quality.md)
[![Maintainability](https://img.shields.io/badge/maintainability-A-brightgreen)](https://docs.proteanhq.com/community/quality/)

---

## Example

A blog `Post` aggregate publishes itself and raises an event. A command
handler receives the `PublishPost` command, creates the post and saves it.

```python
--8<-- "index/001/domain.py:post"
```

1. :material-domain: **Domain**: Registers every element and connects each handler to the messages it handles.
2. :material-cube-outline: **Aggregate**: Holds the fields and the business rules of a post.
3. :material-bell-ring-outline: **Raising an event**: `raise_()` records a domain event for the rest of the system.
4. :material-lightning-bolt: **Event**: An immutable record that a post was published.
5. :material-play-circle-outline: **Command**: A request to publish a post, with the data the handler needs.
6. :material-cog-outline: **Command handler**: Receives the command, creates the aggregate and saves it.
7. :material-database-outline: **Repository**: Adds and loads aggregates on whichever database the domain is configured with.

The [quickstart](./guides/getting-started/quickstart.md) builds this domain,
adds an event handler and a read-optimized projection, and runs it in memory.

---

## Where to start

<div class="grid cards" markdown>

-   __:material-rocket-launch-outline: New to Protean__

    ---

    1. [Install Protean](./guides/getting-started/installation.md).
    2. Save and load a first aggregate in [Hello, Protean!](./guides/getting-started/hello.md).
    3. Build a domain with commands and handlers in the [quickstart](./guides/getting-started/quickstart.md).
    4. Work through the [Bookshelf tutorial](./guides/getting-started/tutorial/index.md).

-   __:material-swap-horizontal: Coming from another framework__

    ---

    [Comparisons](./concepts/comparisons.md) sets Protean beside FastAPI with
    SQLAlchemy, the `eventsourcing` library, Axon and Marten.
    [Choose a path](./guides/pathways/index.md) lists the Protean elements
    that Domain-Driven Design, CQRS and event sourcing each use.

-   __:material-robot-outline: Using an AI assistant__

    ---

    Run [`protean dx install`](./reference/cli/project/dx.md) in your
    project. It writes the instruction files your assistant reads and
    registers Protean's MCP server. [Giving an agent domain
    context](./guides/giving-agents-domain-context.md) shows how the
    assistant reads your domain through that server. The documentation is
    also published as [`llms.txt`](https://docs.proteanhq.com/llms.txt) and
    [`llms-full.txt`](https://docs.proteanhq.com/llms-full.txt).

</div>

---

## Is Protean ready for my project?

Protean is under the [Apache License 2.0](https://github.com/proteanhq/protean/blob/main/LICENSE).
It is pre-1.0 and has one maintainer.

A deprecated Stable API keeps working, with a warning, for at least two minor
releases: an API deprecated in 0.N still works in 0.N+1 and is removed in 0.N+2
at the earliest. The warning names the release that removes it. A security fix
may remove an API sooner. Before 1.0, a minor release may also change a Stable
API without a deprecation period, and a patch release may carry a defect fix
that changes documented behavior. The migration guide for that minor lists each
change.
The [versioning policy](./reference/versioning-policy.md) states the full
contract. The [stable surface](./reference/stable-surface.md) lists the names
it covers.

The [applicability charter](./reference/applicability.md) describes the
systems Protean is built for and the systems it does not suit.

---

## Quality

<div class="grid cards" markdown>

- __:material-test-tube: 20,000+ tests__

    ---

    About three lines of test per line of code. Every pull request runs
    PostgreSQL, Redis and each adapter it touches. Every merge to `main` runs
    every [CI backing service](./community/quality.md#at-a-glance).

- __:material-check-decagram: Zero lint violations__

    ---

    Clean Ruff linting and formatting, enforced on every commit through
    pre-commit hooks.

- __:material-chart-line: A-grade maintainability__

    ---

    95% of source files score in the highest maintainability tier, at an average
    cyclomatic complexity of 3.38.

- __:material-puzzle-outline: Adapters__

    ---

    Databases, message brokers, event stores and caches, each tested on every
    supported Python version. The [adapters reference](./reference/adapters/index.md)
    lists them.

</div>

[:material-arrow-right-box: Full quality report](./community/quality.md){ .md-button }

---

## Documentation map

- [Getting started](./guides/getting-started/installation.md): Installation,
  [Hello, Protean!](./guides/getting-started/hello.md), the
  [quickstart](./guides/getting-started/quickstart.md), the
  [Bookshelf tutorial](./guides/getting-started/tutorial/index.md), and the
  [Fidelis tutorial](./guides/getting-started/es-tutorial/index.md), which
  builds an event-sourced banking ledger.
- [Guides](./guides/index.md): How to define a domain, add business rules,
  change state through commands and handlers, react to events, and run in
  production.
- [How Do I...?](./how-do-i.md): A task index that links each task to its
  guide.
- [Testing](./guides/testing/index.md): Pytest fixtures, from in-memory
  domain model tests to integration tests against real databases.
- [Concepts](./concepts/index.md): The [philosophy](./concepts/philosophy/index.md),
  Domain-Driven Design, CQRS, event sourcing, and the building blocks Protean
  is made of.
- [Patterns & recipes](./patterns/index.md): Recurring designs and their
  trade-offs, such as aggregate sizing, idempotent handlers and event
  versioning.
- [Reference](./reference/index.md): [Configuration](./reference/configuration/index.md)
  in `domain.toml`, [adapters](./reference/adapters/index.md), the
  [server](./reference/server/index.md), the
  [CLI](./reference/cli/index.md) and fields.
- [Migration guides](./reference/migration/index.md): The required changes
  and behaviour differences in each release.
- [Glossary](./glossary.md): The terms these pages use.
- [Contents](./contents.md): Every page, with a one-line description.
- [Community](./community/index.md): Where to ask questions, report a
  problem, or contribute.
