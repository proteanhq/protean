# Tutorial: Building Bookshelf

We build **Bookshelf**, an online bookstore, with Protean. The tutorial starts with one aggregate in one file and ends with a tested package that has a web API, a PostgreSQL database and background processing.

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
- **Production operations**: Message tracing, dead-letter queues, monitoring, and priority lanes

## The Tests We Will Write

By the end, we will have these test files. Chapter 11 creates the first seven files. Chapters 13, 14 and 20 each add one.

| What we build                                 | Chapters | Test file                        |
| --------------------------------------------- | -------- | -------------------------------- |
| The `Money` value object                      | 2        | `tests/test_value_objects.py`    |
| The `Order` aggregate and its business rules  | 3–4      | `tests/test_invariants.py`       |
| The `AddBook` command and its handler         | 5        | `tests/test_commands.py`         |
| Events, and the inventory that reacts to them | 6        | `tests/test_events.py`           |
| The `BookCatalog` projection                  | 7        | `tests/test_projections.py`      |
| The FastAPI endpoints                         | 10       | `tests/test_api.py`              |
| An order from the catalog to confirmation     | 11       | `tests/test_integration.py`      |
| The order fulfillment domain service          | 13       | `tests/test_domain_services.py`  |
| The subscriber for the distributor's messages | 14       | `tests/test_subscribers.py`      |
| The process manager for order fulfillment     | 20       | `tests/test_process_managers.py` |

These tests run in memory. We run the parts from the other chapters by hand: PostgreSQL, the background server, fact events, message tracing, dead-letter queues, monitoring, priority lanes and the storefront queries.

## The five parts

The tutorial has five parts. Read the chapters in order, because each chapter uses the concepts of the chapters before it.

| Part                          | Chapters | What We Build                                                                               |
| ----------------------------- | -------- | ------------------------------------------------------------------------------------------- |
| **I. Building the Domain**    | 1–4      | Aggregates, fields, value objects, entities, and business rules                             |
| **II. Making It Real**        | 5–11     | Commands, events, projections, a real database, project structure, API endpoints, and tests |
| **III. Growing the System**   | 12–15    | Async processing, domain services, external integrations, and fact events                   |
| **IV. Production Operations** | 16–19    | Message tracing, dead-letter queues, monitoring, and priority lanes                         |
| **V. System Mastery**         | 20–22    | Process managers, advanced queries, and the complete architecture                           |

Full Source

In Chapters 1 to 7, each chapter's Full Source is a complete file. Replace `bookshelf.py` with it before you run the chapter.

Which pathway does this tutorial follow?

Chapters 1–4 build the **domain model**, which every pathway shares. Chapters 5–7 add **commands and command handlers, events and event handlers, and projections**, which the [CQRS Pathway](https://docs.proteanhq.com/dev/guides/pathways/cqrs/index.md) covers. The events and event handlers in Chapter 6 apply on every pathway. To call the aggregates from Application Services instead, read Chapters 1–4 and then follow the [DDD Pathway](https://docs.proteanhq.com/dev/guides/pathways/ddd/index.md).

## Prerequisites

- **Python 3.12+**
- **Docker** (from Chapter 8 onward), for PostgreSQL, Redis, and other services

Finish these pages first, in this order:

1. [Installation](https://docs.proteanhq.com/dev/guides/getting-started/installation/index.md)
1. [Hello, Protean!](https://docs.proteanhq.com/dev/guides/getting-started/hello/index.md)
1. [Quickstart](https://docs.proteanhq.com/dev/guides/getting-started/quickstart/index.md)

## Start here

Start with **[Chapter 1: Your First Aggregate](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/01-your-first-aggregate/index.md)** and build your bookstore from the ground up.
