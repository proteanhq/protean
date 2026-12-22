---
description: "A tutorial that builds Bookshelf, an online bookstore, with Protean: aggregates, commands, events, projections, an API, async processing and tests."
search:
  boost: 2
---

# Tutorial: Building Bookshelf

We build **Bookshelf**, a complete online bookstore, with Protean. By the end,
we will have a production-ready application with aggregates, value objects,
commands, events, projections, a FastAPI web
layer, async background processing, external integrations, operational
tooling, and tests.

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
- **Production operations**: Message tracing, dead-letter queues,
  monitoring, and priority lanes

## The five parts

The tutorial has five parts. Read the chapters in order, because each chapter
uses the concepts of the chapters before it.

| Part | Chapters | What We Build |
|------|----------|---------------|
| **I. Building the Domain** | 1–4 | Aggregates, fields, value objects, entities, and business rules |
| **II. Making It Real** | 5–11 | Commands, events, projections, a real database, project structure, API endpoints, and tests |
| **III. Growing the System** | 12–15 | Async processing, domain services, external integrations, and fact events |
| **IV. Production Operations** | 16–19 | Message tracing, dead-letter queues, monitoring, and priority lanes |
| **V. System Mastery** | 20–22 | Process managers, advanced queries, and the complete architecture |

!!! tip "Full Source"
    In Chapters 1 to 7, each chapter's Full Source is a complete file. Replace
    `bookshelf.py` with it before you run the chapter.

!!! info "Which pathway does this tutorial follow?"
    Chapters 1–4 build the **domain model**, which every pathway shares.
    Chapters 5–7 add **commands and command handlers, events and event
    handlers, and projections**, which the
    [CQRS Pathway](../../pathways/cqrs.md) covers. The events and event
    handlers in Chapter 6 apply on every pathway. To call the aggregates from
    Application Services instead, read Chapters 1–4 and then follow the
    [DDD Pathway](../../pathways/ddd.md).

## Prerequisites

- **Python 3.12+**
- **Docker** (from Chapter 8 onward), for PostgreSQL, Redis, and other
  services

Finish these pages first, in this order:

1. [Installation](../installation.md)
2. [Hello, Protean!](../hello.md)
3. [Quickstart](../quickstart.md)

## Start here

Start with **[Chapter 1: Your First Aggregate](01-your-first-aggregate.md)**
and build your bookstore from the ground up.
