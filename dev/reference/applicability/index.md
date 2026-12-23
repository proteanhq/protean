# Applicability charter

This page helps you decide whether Protean fits what you are building. It is as clear about the systems Protean is not for as about the ones it is.

You can check most of Protean's fit for your system in an afternoon. Protean runs entirely in memory, with no database, message broker, or other services to install. So you can build a real slice of your system, see how it feels, and throw it away if it does not fit. The [installation guide](https://docs.proteanhq.com/dev/guides/getting-started/installation/index.md) and [Hello, Protean!](https://docs.proteanhq.com/dev/guides/getting-started/hello/index.md) get you to a running example in a few minutes.

Protean is Apache-2.0 licensed and pre-1.0. See [Before you commit](#before-you-commit) for what the pre-1.0 status means for an upgrade. The short version is that its public surface changes only under a written versioning policy.

______________________________________________________________________

## In one sentence

**Protean is for backend systems in Python where the hard part is the business rules, not moving large volumes of data at very low latency.**

If the difficulty in your system is the rules ("an order cannot ship before it is paid", "a subscription in trial cannot be charged"), Protean is built to help. If the difficulty is raw speed, or moving and crunching enormous amounts of data, it is not.

Systems like these are often **ambitious systems**. You cannot fully see the shape of an ambitious system on day one, and it has to grow safely over years instead of being rebuilt each time it outgrows its last design. Protean is built for ambitious systems in particular. The rest of this page says why, and names the systems Protean is not built for.

______________________________________________________________________

## What Protean is built for

An "aggregate" below means one object and the data it owns, treated as a single unit. That is the main term you need for this page.

**Systems whose hard part is the business rules**, and the states things move through. Protean keeps those rules in one place and checks them on every change, so an object cannot pass through the domain layer in an invalid state.

**New products whose final shape you cannot see yet**: a startup, a brand-new build, a proof of concept meant to become the real thing. You do not have to fix the model, the boundaries, or the technology up front. Start in memory with the simplest approach, let the design emerge, and add richer patterns and real infrastructure as they prove necessary. The model and its tests keep working through those changes, so you extend the prototype into the product instead of rewriting it.

**Systems that start simple and get more demanding over time.** Start plain, then adopt separate read and write models, or a full event history, for the one part of the system that needs them, without disturbing the rest.

**Systems where separate parts of the business must stay in step** by reacting to things that happened. Within one deployment, one part can react to another's events instead of calling it directly or sharing its database, so the parts stay loosely coupled.

**Parts of the system that need a complete history**, such as an audit trail or "what did this look like last month". Record those parts as a stream of events and their state can be rebuilt from that history. You opt in where it is worth the cost.

**Python backends on 3.12 or newer.** Protean is a Python framework, and your model is ordinary, typed Python.

**A system you deploy and run yourself** that may later split into services. Protean fits a single application that you can grow and later divide. Its promises are stated for stores you run, and they do not cover a managed global service.

Protean has adapters for four ports: the database, the broker, the event store and the cache. Each port has an in-memory adapter for development and tests. [Adapters](https://docs.proteanhq.com/dev/reference/adapters/index.md) lists the adapters for each port and the package extra each one needs.

______________________________________________________________________

## What Protean is not built for

If your system is one of these, reach for a different tool. The sooner you see the mismatch, the cheaper it is to act on.

| Shape of system                                                                                                  | Why it is a poor fit                                                                                                                                                                                                                                                                                                                                                                                                                                           | Consider instead                                                                                         |
| ---------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| **Simple create/read/update/delete apps with little logic**                                                      | The parts that protect complex rules are pure overhead when there are no complex rules to protect.                                                                                                                                                                                                                                                                                                                                                             | A standard web framework or a plain database toolkit.                                                    |
| **Systems whose main challenge is speed or data volume** (ad bidding, high-frequency trading, packet processing) | Protean checks every change and processes work one object at a time on the Python runtime. That favours correctness over the lowest possible latency.                                                                                                                                                                                                                                                                                                          | A purpose-built low-latency service, often written in another language.                                  |
| **Analytics, reporting, or data-processing pipelines**                                                           | Protean handles transactions one business action at a time. It is not an engine for computing over huge datasets in batches or streams.                                                                                                                                                                                                                                                                                                                        | A stream processor or a data warehouse.                                                                  |
| **Systems whose database schema is designed first** and then mapped onto objects                                 | Protean derives the tables from the model and [generates the migrations](https://docs.proteanhq.com/dev/reference/cli/data/database/#protean-db-migrate) from it. The rules live in the code, and each object has one simple identity. Uniqueness is the exception: you can declare unique fields and unique or partial indexes, and the database enforces them. If a schema you design by hand is your real model, you will be working against the framework. | A database toolkit or ORM that maps objects onto an existing schema.                                     |
| **Adding Protean on top of an existing app** by wrapping its current database models                             | Protean manages persistence for the objects it owns, through its own layer. It does not adopt or wrap the models an existing app already has.                                                                                                                                                                                                                                                                                                                  | Introduce Protean for a new, separate part of the system instead of retrofitting it onto current models. |
| **Real-time collaborative editing** where concurrent edits are merged automatically                              | When two changes collide, Protean detects the conflict and rejects one. It does not merge them.                                                                                                                                                                                                                                                                                                                                                                | A library built for automatic conflict resolution.                                                       |
| **Active-active across regions with strong consistency everywhere**                                              | Its promises are stated for a single deployment against stores you run, not for one global, always-consistent system.                                                                                                                                                                                                                                                                                                                                          | A globally distributed database with its own consistency model.                                          |
| **Anything that is not a Python backend**: other languages, or the frontend and UI                               | Protean is a backend Python framework. It can expose your system over HTTP through [FastAPI](https://docs.proteanhq.com/dev/guides/fastapi/index.md), but it is not a user-interface toolkit or a multi-language runtime.                                                                                                                                                                                                                                      | The native framework for that language or layer.                                                         |
| **One-off scripts and short-lived jobs**                                                                         | The upfront structure pays off across a long-lived system, and is pure cost for something you run once.                                                                                                                                                                                                                                                                                                                                                        | A plain script. Reach for Protean when the system has to last.                                           |

______________________________________________________________________

## What you keep control of

When you pick the wrong framework, the cost is not the first week. It is the years afterwards spent unable to move off it. So here is what Protean does and does not take over.

- **Your model is plain Python that you own**: Each element subclasses a Protean base class, such as `Aggregate`, and its methods are plain Python. Protean generates no code you cannot read. A newcomer can read a class and understand what it does.
- **Infrastructure is configuration**: You choose the database, broker, or cache with a setting. When you swap one for another, or swap in-memory for a real one, your domain code does not change. The consistency guarantees change with the store: Elasticsearch, for example, has no transactions. See the [guarantees](https://docs.proteanhq.com/dev/reference/guarantees/index.md) for each store.
- **There are escape hatches**: When the defaults do not fit, you can supply your own database models, write raw queries, or use a specific database's features directly.
- **You can test the whole model in memory**, with no services running, which keeps the feedback loop fast. See [Test your application](https://docs.proteanhq.com/dev/guides/testing/index.md).
- **Leaving is bounded**: If you build on Protean and later move off, you keep the business logic as plain Python. What you would replace is the wiring around it: persistence, and the event and handler plumbing.

Protean also states its promises in writing and tests against them. See the [guarantees](https://docs.proteanhq.com/dev/reference/guarantees/index.md) for what it holds per store, and the [versioning policy](https://docs.proteanhq.com/dev/reference/versioning-policy/index.md) for what an upgrade can and cannot do to your code.

______________________________________________________________________

## Scale and how you run it

Most business systems fall between the two extremes this page rules out. Ordinary web, API, and line-of-business backends, and SaaS products, are well within what Protean is built to handle. Protean is not designed for the two extremes: the lowest-latency work and the highest-volume data processing.

Protean publishes no benchmarks. Measure throughput and latency on a slice of your own system, with the stores you plan to run.

Protean is built for systems that grow in complexity, and its scaling model follows from that.

- **The unit of consistency is one object and the data it owns**: You scale by keeping those small and splitting the data across many of them, rather than by locking large graphs of objects in one transaction.
- **Background work scales across many workers**: You can spread background processing across workers to keep up with load.
- **One kind of background reader runs as a single writer by design**: An event-store subscription is not meant to be cloned across workers. By default, Protean refuses to start more than one of it, on a best-effort basis. When you need that kind of work to scale out, use a stream subscription, which is built for it. See [Single writer](https://docs.proteanhq.com/dev/reference/guarantees/#single-writer).
- **Background processing needs an always-on worker**: The background engine and its retry and delivery machinery need a process that keeps running. For this reason the background side of Protean does not fit a scale-to-zero or serverless-function model. When Protean handles work synchronously, inside a normal request, it needs no always-on worker.

A few things are deliberately out of scope, and the [guarantees reference](https://docs.proteanhq.com/dev/reference/guarantees/#out-of-scope) lists them. Two of them are nesting one transaction inside another and delivering events to separately-deployed parts of the system, which is not yet a firm promise.

For the exact promises on ordering, delivery, consistency, and isolation per store, read the [guarantees reference](https://docs.proteanhq.com/dev/reference/guarantees/index.md). The guarantees reference is the precise contract. This page helps you decide whether that contract applies to your system.

______________________________________________________________________

## Running in production

- [Production deployment](https://docs.proteanhq.com/dev/guides/server/production-deployment/index.md): Run the server under systemd, Docker or Kubernetes, and scale it.
- [Health checks](https://docs.proteanhq.com/dev/reference/server/hardening/#health-checks): The probe endpoints and the `[server.health]` settings.
- [OpenTelemetry](https://docs.proteanhq.com/dev/guides/server/opentelemetry/index.md): Export traces and metrics.
- [Monitoring](https://docs.proteanhq.com/dev/guides/server/monitoring/index.md): Watch message processing in the Observatory dashboard.
- [Dead-letter queues](https://docs.proteanhq.com/dev/guides/server/dead-letter-queues/index.md): Inspect, replay and purge failed messages.
- [Server hardening reference](https://docs.proteanhq.com/dev/reference/server/hardening/index.md): Every hardening option and its default.
- [`protean db migrate`](https://docs.proteanhq.com/dev/reference/cli/data/database/#protean-db-migrate): Write a migration for the model's changes. `protean db upgrade` applies it.

______________________________________________________________________

## Before you commit

Work through these:

- **Where is the hard part of your system?** If the hard part is business rules, your system is in scope. If the hard part is speed or data volume, your system is out of scope.
- **Would you describe your system as objects with rules, and things that happen to them over time?** If that description does not fit, the framework will not either.
- **Do the shipped [adapters](https://docs.proteanhq.com/dev/reference/adapters/index.md) cover your datastore?** If your store is not on the list and no one is available to write an adapter for it, that is a real cost.
- **Do the [guarantees](https://docs.proteanhq.com/dev/reference/guarantees/index.md) cover what your system relies on?** If you need something they place out of scope, plan for it or pick another tool.
- **Is your team ready to learn the modeling approach?** Protean is built around Domain-Driven Design. Those are standard, widely documented patterns, so the skills transfer, but expect a learning curve if they are new to your team.
- **Do you call the event store or a broker directly?** `domain.event_store.append(...)` and `domain.brokers["default"].publish(...)` are [Provisional](https://docs.proteanhq.com/dev/reference/stable-surface/#what-is-provisional): a minor release can change them with a changelog notice and no deprecation period.
- **Is a pre-1.0 framework acceptable for your commitment?** Protean's public surface changes only under a written [versioning policy](https://docs.proteanhq.com/dev/reference/versioning-policy/index.md). Before 1.0, that policy lets a minor release change a Stable API without a deprecation period. It also lets a patch release carry a defect fix that changes documented behavior. A few promises are still marked interim. Weigh that against how long-lived your system needs to be.

For the thinking behind these boundaries, see the [philosophy](https://docs.proteanhq.com/dev/concepts/philosophy/index.md), which applies the same test to Protean itself.

______________________________________________________________________

## Related reading

- [Hello, Protean!](https://docs.proteanhq.com/dev/guides/getting-started/hello/index.md): Build and run a real slice in a few minutes.
- [Why Protean?](https://docs.proteanhq.com/dev/why-protean/index.md): The four capabilities Protean is built around.
- [Comparisons](https://docs.proteanhq.com/dev/concepts/comparisons/index.md): How Protean compares with FastAPI and SQLAlchemy, Django, the `eventsourcing` library, KurrentDB, Axon Framework and Marten.
- [Consistency & delivery guarantees](https://docs.proteanhq.com/dev/reference/guarantees/index.md): The exact promises per store.
- [Versioning policy](https://docs.proteanhq.com/dev/reference/versioning-policy/index.md): What a version number promises, so you can plan upgrades.
- [Stable surface](https://docs.proteanhq.com/dev/reference/stable-surface/index.md): Which parts of Protean the compatibility contract covers.
- [Philosophy & design principles](https://docs.proteanhq.com/dev/concepts/philosophy/index.md): The thinking behind the boundaries above.
- [Choose a path](https://docs.proteanhq.com/dev/guides/pathways/index.md): Where to start, and how to grow from it.
