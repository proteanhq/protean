# Test Your Application

DDD CQRS ES

Because the domain model is separated from infrastructure, you can test all of it with fast in-memory adapters, and bring in the real technologies only where a test needs them.

## How to think about testing

Protean encourages a layered testing strategy that mirrors how you build your application:

1. **Test domain logic, not framework mechanics**: You don't need to verify that `String(required=True)` raises a validation error. Focus on *your* business rules, invariants, and state transitions.
1. **Avoid mocks**: Use real (in-memory) adapters instead. They behave like production adapters but need no infrastructure. Reserve mocks for rare cases like external API calls.
1. **Test the whole flow**: Commands, events, handlers, and projections work together. Validate their interactions, not just individual units.
1. **Cover the domain fully**: Domain model code, command handlers, event handlers, and application services are worth covering completely. Configuration files, setup scripts, and adapter glue code are not.

## Testing Layers

You can test a Protean application in three complementary layers:

| Layer            | What You Test                                                             | How You Test                                                                         |
| ---------------- | ------------------------------------------------------------------------- | ------------------------------------------------------------------------------------ |
| **Domain Model** | State transitions, invariants, custom value object logic, domain services | Unit tests, instantiate objects directly and assert state                            |
| **Application**  | Commands, command handlers, event handlers, application services          | BDD-style tests, Given a state, When a command is processed, Then verify outcomes    |
| **Integration**  | Full flows across aggregates, projections, and infrastructure             | End-to-end tests, process commands, verify events, check projections and persistence |

Each layer tests more of the application than the layer before it. Domain model tests are fast and isolated. Application tests exercise the orchestration layer. Integration tests verify that everything works together.

## Coverage Goals

The goal is **100% test coverage** on all business logic:

- **Always cover:** Aggregates, entities, value objects, invariants, domain services, commands, command handlers, event handlers, application services, projections, projectors.
- **Exclude from coverage targets:** Configuration files (`domain.toml`), framework setup, adapter wiring, `__init__.py` files, and infrastructure bootstrapping code.

## Pytest Plugin and `DomainFixture`

Protean ships with a **pytest plugin** that is automatically activated when Protean is installed. It sets `PROTEAN_ENV` from the `--protean-env` option before test collection (so `domain.toml` environment overlays are applied) and registers standard test-category markers. The plugin sets `PROTEAN_ENV` only when it is unset, so a value already set in your shell wins over the option. Run `unset PROTEAN_ENV` before `pytest --protean-env`.

Protean also provides `DomainFixture`, a test lifecycle manager that initializes the domain, sets up and tears down the database schema, and after each test clears the data in the database providers, the brokers and the event store. Caches keep their data. See [Fixtures and Patterns](https://docs.proteanhq.com/dev/guides/testing/fixtures-and-patterns/index.md) for full details and recipes.

## Dual-Mode Testing

Each memory adapter implements its port and the capabilities it declares. The memory database, for example, simulates transactions and has no native JSON column. Its [capability list](https://docs.proteanhq.com/dev/reference/adapters/database/memory/#capabilities) names what it supports. **Dual-mode testing** runs the same test suite with in-memory adapters for fast feedback and with real infrastructure for final validation.

```
# Fast — no Docker, no databases
pytest --protean-env memory

# Real PostgreSQL, Redis, Message DB, when the [test] overlay names them
pytest
```

Switch modes with a single CLI flag, with no change to test code. Add a `[memory]` overlay to your `domain.toml` and every test, fixture, and BDD scenario runs in both modes.

See the [Dual-Mode Testing](https://docs.proteanhq.com/dev/patterns/dual-mode-testing/index.md) guide for the full setup, CI configuration, and guidance on when modes may diverge.

## Guides in this section

- **[Domain Model Tests](https://docs.proteanhq.com/dev/guides/testing/domain-model-tests/index.md)**: Unit testing aggregates, entities, value objects, invariants, and domain services.
- **[Application Tests](https://docs.proteanhq.com/dev/guides/testing/application-tests/index.md)**: BDD-style testing of commands, handlers, and application services.
- **[Event Sourcing Tests](https://docs.proteanhq.com/dev/guides/testing/event-sourcing-tests/index.md)** ES, fluent test DSL for event-sourced aggregates using `protean.testing.given`.
- **[Integration Tests](https://docs.proteanhq.com/dev/guides/testing/integration-tests/index.md)**: End-to-end flows with real infrastructure adapters.
- **[Test Query Shape](https://docs.proteanhq.com/dev/guides/testing/query-shape-tests/index.md)**: Assert query count and shape (round trips, subquery wraps, over-fetch) to catch query-cost regressions.
- **[Fixtures and Patterns](https://docs.proteanhq.com/dev/guides/testing/fixtures-and-patterns/index.md)**: Reusable pytest fixtures, `DomainFixture`, and `conftest.py` recipes for Protean projects.
