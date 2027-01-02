# Dual-Mode Testing with Memory and Real Adapters

Quick Start

Already familiar with the concept? [Add a `[memory]` overlay](https://docs.proteanhq.com/dev/guides/testing/fixtures-and-patterns/#add-a-memory-overlay) to your `domain.toml` and run `pytest --protean-env memory`.

## The Problem

Production Protean applications use real infrastructure, PostgreSQL for persistence, Redis for message brokering, Message DB for event sourcing. Tests that run against these services provide high confidence but come with costs:

- **Docker required**: Every developer needs PostgreSQL, Redis, and Message DB running locally. CI jobs need service containers. A fresh contributor cannot run the test suite without first starting infrastructure.
- **Slow setup**: Schema creation, service health checks, and network round trips add seconds to every test run. A suite that takes 20 seconds with in-memory adapters takes 60+ seconds against real databases.
- **Flaky failures**: Network timeouts, port conflicts, and stale containers cause test failures unrelated to business logic. Developers learn to distrust test results.

These costs are worth paying for final validation, but they are too high for the rapid feedback loops that drive development. You want to run tests after every change, and you want them to finish in seconds.

______________________________________________________________________

## The Pattern

Run the **same test suite** in two modes:

| Mode       | Adapters                                              | When to Use                                                   |
| ---------- | ----------------------------------------------------- | ------------------------------------------------------------- |
| **Memory** | In-memory database, inline broker, memory event store | Local development, pre-commit checks, CI fast lane            |
| **Real**   | PostgreSQL, Redis, Message DB                         | Final CI validation, debugging infrastructure-specific issues |

Protean's memory adapters implement the **same ports** as real adapters. Consider a test that creates an aggregate, processes a command, and verifies a projection. The test passes whether the aggregate is stored in a Python dictionary or a PostgreSQL table, as long as it uses only capabilities the memory adapter declares. By switching adapters at the configuration level, you get two modes from one test suite with no change to test code.

```
                 ┌─────────────────┐
                 │   Test Suite    │
                 │  (unchanged)    │
                 └────────┬────────┘
                          │
              ┌───────────┴───────────┐
              │                       │
     ┌────────▼────────┐     ┌───────▼────────┐
     │  Memory Mode    │     │   Real Mode    │
     │  (no Docker)    │     │  (with Docker) │
     │                 │     │                │
     │  memory DB      │     │  PostgreSQL    │
     │  inline broker  │     │  Redis         │
     │  memory events  │     │  Message DB    │
     └─────────────────┘     └────────────────┘
```

______________________________________________________________________

## How Protean Supports This

Protean provides three mechanisms that make dual-mode testing natural:

### 1. Memory Adapters as Defaults

Protean's default configuration uses in-memory adapters for everything:

```
# fragment
# Protean's built-in defaults
"databases": {"default": {"provider": "memory"}},
"event_store": {"provider": "memory"},
"brokers": {"default": {"provider": "inline"}},
"caches": {"default": {"provider": "memory"}},
```

Each memory adapter implements its port and the capabilities it declares: create, read, update, delete, filtering, sorting, stream reads, consumer groups, and data reset. The adapters store data in Python dictionaries and lists instead of external services. The memory database declares fewer capabilities than PostgreSQL. It simulates transactions and has no native JSON column. Its [capability list](https://docs.proteanhq.com/dev/reference/adapters/database/memory/#capabilities) names what it supports.

### 2. Environment Overlays in `domain.toml`

The `domain.toml` configuration file supports environment-specific sections that are deep-merged on top of the base configuration when `PROTEAN_ENV` is set. The fixtures guide has [a `domain.toml` with a `[test]` and a `[memory]` overlay](https://docs.proteanhq.com/dev/guides/testing/fixtures-and-patterns/#add-a-memory-overlay).

When `PROTEAN_ENV=memory`, the `[memory]` section is deep-merged on top of the base configuration, replacing the adapter providers. Leftover keys like `database_uri` and `URI` remain but are harmlessly ignored by memory adapters.

### 3. The `--protean-env` Pytest Option

Protean's pytest plugin registers a `--protean-env` CLI option (default: `test`) that sets `PROTEAN_ENV` before pytest loads `conftest.py`. Domain instances read `domain.toml` at construction time, so the overlay that the option names applies to a domain imported in a `conftest.py` or a test module:

```
# Real adapters (default)
pytest                            # PROTEAN_ENV=test

# Memory adapters
pytest --protean-env memory       # PROTEAN_ENV=memory
```

Test code and `conftest.py` stay the same in both modes. The option replaces a `PROTEAN_ENV` already set in your shell. A plain `pytest` keeps the shell's value, as the [plugin reference](https://docs.proteanhq.com/dev/reference/testing/pytest-plugin/#cli-options) describes.

______________________________________________________________________

## Applying the Pattern

The fixtures guide gives the steps:

- [Add a `[memory]` overlay](https://docs.proteanhq.com/dev/guides/testing/fixtures-and-patterns/#add-a-memory-overlay)
- [Run the tests in memory](https://docs.proteanhq.com/dev/guides/testing/fixtures-and-patterns/#run-the-tests-in-memory)
- [Add Makefile targets](https://docs.proteanhq.com/dev/guides/testing/fixtures-and-patterns/#add-makefile-targets)
- [Add a CI fast lane](https://docs.proteanhq.com/dev/guides/testing/fixtures-and-patterns/#add-a-ci-fast-lane)

______________________________________________________________________

## Multi-Domain Applications

For applications with multiple bounded contexts (each with its own `domain.toml`), the pattern scales naturally. Each domain gets a `[memory]` overlay for the adapters it uses:

```
src/
├── identity/
│   └── domain.toml    # [memory] overlay → memory adapters
├── catalogue/
│   └── domain.toml    # [memory] overlay → memory adapters
└── ordering/
    └── domain.toml    # [memory] overlay → memory adapters
```

Since `--protean-env memory` sets a single `PROTEAN_ENV` environment variable, every domain loads its own `[memory]` overlay automatically. No per-domain switching logic is needed.

______________________________________________________________________

## What Works in Both Modes

The following features work in both memory and real mode, within the capabilities each memory adapter declares:

- **Aggregate persistence**: Create, read, update, delete via repositories
- **Query filtering**: Exact match, contains, gt/lt, in, and other lookups
- **Sorting and pagination**: Order by any field, limit/offset
- **Event sourcing**: Append events, replay from stream, snapshots
- **Event store reads**: Stream filtering, category queries, position tracking
- **Command processing**: Synchronous `domain.process()` with UoW commit
- **Event handling**: Handlers fire during UoW commit (sync mode)
- **Projections**: Projectors update read models from domain events
- **Outbox pattern**: Events written to outbox table in same transaction
- **Data reset**: `clear()` on providers, brokers and the event store removes all state between tests

______________________________________________________________________

## When Modes May Diverge

In rare cases, tests may behave differently between modes:

- **Database-specific SQL**: If a test relies on PostgreSQL-specific features (JSON operators, full-text search, advisory locks), the memory provider won't support it. These are infrastructure concerns, not domain logic, and should be isolated to integration tests.
- **Concurrent access**: The memory provider uses thread-local locks, not database-level isolation. Tests that verify concurrent write behavior may need real adapters.
- **Message ordering**: The inline broker provides FIFO ordering within a single process. Redis Streams provide ordering across distributed consumers. If your tests verify multi-consumer ordering, use real adapters.

Within the capabilities a memory adapter declares, a difference from the real adapter in domain behavior is a bug in the memory adapter.

______________________________________________________________________

## Summary

| Aspect             | Memory Mode                         | Real Mode                                |
| ------------------ | ----------------------------------- | ---------------------------------------- |
| **Command**        | `pytest --protean-env memory`       | `pytest` (default: `--protean-env test`) |
| **Infrastructure** | None                                | Docker (PostgreSQL, Redis, Message DB)   |
| **Speed**          | Fast (seconds)                      | Slower (tens of seconds)                 |
| **Config**         | `[memory]` overlay in `domain.toml` | `[test]` overlay in `domain.toml`        |
| **Test code**      | Unchanged                           | Unchanged                                |
| **conftest.py**    | Unchanged                           | Unchanged                                |
| **CI cost**        | Low (no service containers)         | Higher (service startup + health checks) |
| **Use case**       | Development, pre-commit, fast CI    | Final validation, infra debugging        |

The pattern follows a simple principle: **your domain logic should not know or care which adapter is active**. If it does, that is a sign that infrastructure concerns have leaked into the domain model.

______________________________________________________________________

Related reading

**Guides:**

- [Testing Guide](https://docs.proteanhq.com/dev/guides/testing/index.md): Overview of Protean's testing strategy.
- [Fixtures and Patterns](https://docs.proteanhq.com/dev/guides/testing/fixtures-and-patterns/index.md): `DomainFixture` and `conftest.py` recipes that work with both modes.
- [Integration Tests](https://docs.proteanhq.com/dev/guides/testing/integration-tests/index.md): Writing tests that exercise real infrastructure.

**Related patterns:**

- [Setting Up and Tearing Down Databases](https://docs.proteanhq.com/dev/patterns/setting-up-and-tearing-down-database-for-tests/index.md): Schema and data lifecycle management for real-adapter tests.
- [Testing Domain Logic in Isolation](https://docs.proteanhq.com/dev/patterns/testing-domain-logic-in-isolation/index.md): Test aggregates and domain services without infrastructure.

**Reference:** [Configuration](https://docs.proteanhq.com/dev/reference/configuration/index.md): Full reference for `domain.toml` environment overlays.
