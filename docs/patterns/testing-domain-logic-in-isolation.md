# Testing Domain Logic in Isolation

## The Problem

A developer writes tests for an order placement feature:

```python
# fragment
from isolation_shop.domain import domain


class TestPlaceOrder:

    def test_place_order(self):
        command = PlaceOrder(
            order_id="ord-123",
            customer_id="cust-456",
            items=[{"product_id": "p-1", "quantity": 2, "unit_price": 10.0}],
            total=20.0,
        )
        domain.process(command)

        repo = domain.repository_for(Order)
        order = repo.get("ord-123")
        assert order.status == "placed"
        assert order.total == 20.0
```

This test works, but it tests the entire pipeline: command deserialization,
handler dispatch, repository operations, and aggregate behavior, all in one
test. When it fails, which part broke? The test doesn't tell you. It needs the
application's domain initialized with every element of the flow, a domain
context for each test and a repository. It's slow relative to a unit test and
tests more than it intends to.

The deeper problem: when tests can only exercise business logic through the
handler pipeline, developers write fewer tests. Each such test builds a
command, processes it and reads the aggregate back from a repository. That
overhead discourages testing edge cases, boundary conditions, and specific
business rules. The domain model (the most important part of the system) ends
up being the least tested.

---

## The Pattern

Test domain logic **directly on domain objects** (aggregates, value objects,
entities, and domain services) without handlers, repositories, commands, or
infrastructure. These are **unit tests** that exercise business rules in
isolation.

```
Application test (whole pipeline):
  Command → Handler → Repository → Aggregate → Event → Database
  (tests the plumbing)

Domain model test (domain in isolation):
  Aggregate → call method → assert state
  (tests the business logic)
```

Both types of tests are valuable. But domain model tests should be the
**majority** of your test suite because they test the most important code
(business rules) with the least overhead (no infrastructure).

---

## Applying the Pattern

Here is the order placement feature again, tested on the aggregate. Each test
builds an `Order`, calls a method and asserts the resulting state:

```python
# fragment
--8<-- "patterns/testing-domain-logic-in-isolation/test_aggregates.py:placement"
```

No repository, handler or command takes part, so a failure points at the rule.
Give each business rule its own test.

[Domain Model Tests](../guides/testing/domain-model-tests.md) shows the same
approach for events, entities, value objects, invariants and domain services.
[Application Tests](../guides/testing/application-tests.md) and
[Integration Tests](../guides/testing/integration-tests.md) cover the code that
needs the pipeline.

---

## The Testing Pyramid

```
                    /\
                   /  \
                  /    \
                 /Integ-\        Few: Full flows with real infrastructure
                / ration \
               /----------\
              / Application\     Some: Commands, handlers, services
             /--------------\
            /  Domain Model  \   Many: Aggregates, value objects, services
           /__________________\
```

- **Domain model tests (base):** Fast and focused. Test every
  business rule, every edge case, every state transition. These are your
  primary tests.

- **Application tests (middle):** Verify that commands flow through handlers,
  aggregates are persisted correctly, and events are delivered to handlers.

- **Integration tests (top):** Verify the full system with real databases
  and brokers. Test critical paths only, because these tests are slow.

---

## Summary

| Test Type | What It Tests | Setup Needed | Speed | Coverage Goal |
|-----------|--------------|-------------|-------|---------------|
| Domain model: aggregates and entities | Business rules, invariants, state changes | Just the aggregate | Very fast | Comprehensive |
| Domain model: value objects | Concept rules, operations | Just the value object | Very fast | All validations |
| Domain model: domain services | Cross-aggregate coordination | Aggregates (no repositories) | Very fast | All paths |
| Application | Handler and repository pipeline | Initialized domain | Medium | Critical paths |
| Integration | Full system behavior | Real infrastructure | Slow | Happy paths |

Domain logic is the most important code in your system. Test it directly,
without infrastructure, in isolation. Construct aggregates, call their methods,
and assert the results. Use application tests to
check the pipeline, and integration tests to check real infrastructure.

!!! tip "Run all test layers in both modes"
    Domain model tests need no adapters. Application and integration tests can use
    them too, with Protean's [Dual-Mode Testing](dual-mode-testing.md). A
    single `pytest --protean-env memory` flag switches every adapter to its
    in-memory equivalent. Run fast during development, then validate against
    real infrastructure in CI.

---

!!! tip "Related reading"
    **Concepts:**

    - [Aggregates](../concepts/building-blocks/aggregates.md): Aggregate structure and invariants.
    - [Value Objects](../concepts/building-blocks/value-objects.md): Testing immutable domain concepts.

    **Guides:**

    - [Domain Model Tests](../guides/testing/domain-model-tests.md): Unit testing aggregates, entities, and value objects.
    - [Fixtures and Patterns](../guides/testing/fixtures-and-patterns.md): Reusable pytest fixtures and test recipes.
