# Tutorial: Building Bookshelf

We build **Bookshelf**, a complete online bookstore, with Protean. By the end, we will have a production-ready application with aggregates, value objects, commands, events, projections, a FastAPI web layer, async background processing, external integrations, operational tooling, and tests.

## What We Will Build

- A **Book** catalog with rich fields and value objects
- An **Order** system with child entities and business rules
- An **Inventory** tracker that reacts to events automatically
- **Commands** that express intent and **events** that record what happened
- A **BookCatalog** projection for fast browsing queries
- Real **database persistence** with PostgreSQL
- A proper **project structure** with auto-discovery
- A **FastAPI** web layer exposing commands and projections
- **Async processing** with the Protean server and Redis
- **Domain services** for cross-aggregate business logic
- **External integrations** via subscribers
- **Production operations**: Monitoring, tracing, dead-letter queues, and bulk imports

## The five parts

The tutorial is divided into five parts. Each chapter builds on the previous one, growing the Bookshelf application step by step.

| Part                          | Chapters | What We Build                                                                               |
| ----------------------------- | -------- | ------------------------------------------------------------------------------------------- |
| **I. Building the Domain**    | 1–4      | Aggregates, fields, value objects, entities, and business rules                             |
| **II. Making It Real**        | 5–11     | Commands, events, projections, a real database, project structure, API endpoints, and tests |
| **III. Growing the System**   | 12–15    | Async processing, domain services, external integrations, and fact events                   |
| **IV. Production Operations** | 16–19    | Message tracing, dead-letter queues, monitoring, and bulk imports                           |
| **V. System Mastery**         | 20–22    | Process managers, advanced queries, and the complete architecture                           |

Cumulative Codebase

Each chapter builds on the previous one. The code you write in Chapter 1 grows throughout the tutorial into a complete application. Follow along in order for the best experience.

Which pathway does this tutorial follow?

Chapters 1–4 build the **domain model**, which every pathway shares. Chapters 5–7 add **commands and command handlers, events and event handlers, and projections**, which the [CQRS Pathway](https://docs.proteanhq.com/dev/guides/pathways/cqrs/index.md) covers. The events and event handlers in Chapter 6 apply on every pathway. To call the aggregates from Application Services instead, read Chapters 1–4 and then follow the [DDD Pathway](https://docs.proteanhq.com/dev/guides/pathways/ddd/index.md).

## Prerequisites

- **Python 3.12+**
- **Protean installed**: See [Installation](https://docs.proteanhq.com/dev/guides/getting-started/installation/index.md)
- **Familiarity with [Hello, Protean!](https://docs.proteanhq.com/dev/guides/getting-started/hello/index.md)**: The tutorial assumes you've seen a basic Protean domain (the [Quickstart](https://docs.proteanhq.com/dev/guides/getting-started/quickstart/index.md) is also recommended)
- **Docker** (from Chapter 8 onward), for PostgreSQL, Redis, and other services

## Start here

Start with **[Chapter 1: Your First Aggregate](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/01-your-first-aggregate/index.md)** and build your bookstore from the ground up.
