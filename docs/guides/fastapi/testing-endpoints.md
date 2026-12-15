# Endpoint Tests

Protean endpoints are thin adapters. They translate HTTP into domain commands
and let `domain.process()` handle the rest. An endpoint test checks that the
HTTP layer dispatches the right command and returns the right response, while
the domain runs the business logic. This separation keeps endpoint
tests simple.

## What You're Actually Testing

Endpoint tests check how an endpoint connects HTTP requests to your domain.
They verify:

- **Request → Command translation**: Does the endpoint extract the right
  data from the request and build the correct command?
- **Response shaping**: Does the endpoint return the right status code
  and body for success and failure cases?
- **Error mapping**: Do domain exceptions become the correct HTTP errors?

They do *not* test business logic, that belongs in [domain model
tests](../testing/domain-model-tests.md) and [application
tests](../testing/application-tests.md).

## Setup

### Install dependencies

```shell
pip install fastapi httpx
```

Or with uv:

```shell
uv add fastapi httpx
```

!!! note
    FastAPI's `TestClient` is powered by
    [httpx](https://www.python-httpx.org/) internally. You need `httpx`
    installed for `TestClient` to work.

### Project layout

A typical Protean + FastAPI project separates the domain from the web layer:

```
myapp/
├── domain.py              # Domain instance + element discovery
├── models.py              # Aggregates, entities, value objects
├── commands.py            # Commands
├── handlers.py            # Command handlers, event handlers
├── api.py                 # FastAPI app + endpoints
└── domain.toml            # Configuration
tests/
├── conftest.py            # Domain fixture + FastAPI client
├── unit/                  # Domain model tests
├── bdd/                   # Application tests (pytest-bdd)
└── api/                   # Endpoint tests ← this guide
    ├── conftest.py        # API-specific fixtures
    ├── test_create_order.py
    └── test_get_customer.py
```

### The example app

Take a small bookstore app. A customer places an order for books, and an event
handler takes the ordered books out of stock:

```python
--8<-- "guides/fastapi/testing-endpoints/001/domain.py:domain-imports"
--8<-- "guides/fastapi/testing-endpoints/001/domain.py:domain"
```

In the layout above, this code is in `myapp/`, and each example below goes in
the file named in its title. The examples leave out the imports of `domain` and
the elements from `myapp`, so each block shows only the new code.

### The `conftest.py` recipe

Endpoint tests need two things: a domain that processes commands synchronously,
and a FastAPI `TestClient` wired to that domain.

```python title="tests/conftest.py"
--8<-- "guides/fastapi/testing-endpoints/001/domain.py:pytest-import"
--8<-- "guides/fastapi/testing-endpoints/001/domain.py:fixture-import"
--8<-- "guides/fastapi/testing-endpoints/001/domain.py:conftest"
```

```python title="tests/api/conftest.py"
--8<-- "guides/fastapi/testing-endpoints/001/domain.py:pytest-import"
--8<-- "guides/fastapi/testing-endpoints/001/domain.py:client-import"
--8<-- "guides/fastapi/testing-endpoints/001/domain.py:client"
```

These two `conftest.py` files are the whole setup. The root `conftest.py` uses
`DomainFixture` to set up the domain and to clean up its data after each test.
The API-specific `conftest.py` provides the client.
Every test starts with a clean slate, no leftover data from previous tests.

!!! tip "Why a separate `tests/api/conftest.py`?"
    Keeping the `TestClient` fixture local to `tests/api/` avoids creating
    the FastAPI app for domain model tests and BDD tests that don't need it.
    pytest's conftest hierarchy means `_ctx` (domain context) is still
    available from the root.

## Testing `domain.process()` endpoints

In the most common Protean endpoint pattern, the endpoint accepts a request,
builds a command, and hands it to `domain.process()`:

```python title="myapp/api.py"
--8<-- "guides/fastapi/testing-endpoints/001/domain.py:api-imports"
--8<-- "guides/fastapi/testing-endpoints/001/domain.py:api"
```

### The happy path

```python title="tests/api/test_create_order.py"
--8<-- "guides/fastapi/testing-endpoints/001/domain.py:happy-path"
```

Each test follows three steps:

1. **Seed**: Set up the preconditions using repositories directly.
2. **Act**: Make an HTTP request through the `TestClient`.
3. **Assert**: Check the HTTP response.

The `DomainContextMiddleware` pushes the domain context for the request,
so `current_domain` resolves correctly inside the endpoint. Because
`command_processing` is set to `"sync"`, the command handler runs immediately.
By the time the response returns, all side effects (aggregate creation, events,
projections) have completed.

### Verifying side effects

Sometimes you want to verify what happened *inside* the domain after the
endpoint returns. Query the repository directly:

```python
--8<-- "guides/fastapi/testing-endpoints/001/domain.py:side-effects"
```

### Testing error responses

With `register_exception_handlers` in place, domain exceptions become
proper HTTP errors automatically:

```python
--8<-- "guides/fastapi/testing-endpoints/001/domain.py:errors"
```

The endpoint code doesn't need try/except. It raises domain exceptions
naturally, and the exception handlers translate them into HTTP responses. This
keeps endpoints thin and tests focused on behavior.

## Testing query endpoints

Query endpoints read from repositories or projections. They don't process
commands:

```python title="myapp/api.py"
--8<-- "guides/fastapi/testing-endpoints/001/domain.py:query-endpoint"
```

```python title="tests/api/test_get_customer.py"
--8<-- "guides/fastapi/testing-endpoints/001/domain.py:query-tests"
```

## Testing event-driven side effects through endpoints

When a command triggers events that cause cross-aggregate side effects,
sync processing ensures everything completes before the response returns:

```python
--8<-- "guides/fastapi/testing-endpoints/001/domain.py:event-side-effects"
```

With `event_processing = "sync"`, event handlers and projectors fire
synchronously within the same request. This gives you full end-to-end
confidence without needing to poll or wait.

## Fixture patterns for endpoint tests

### Seed data fixture

When multiple tests need the same preconditions:

```python title="tests/api/conftest.py"
--8<-- "guides/fastapi/testing-endpoints/001/domain.py:pytest-import"
--8<-- "guides/fastapi/testing-endpoints/001/domain.py:client-import"
--8<-- "guides/fastapi/testing-endpoints/001/domain.py:client"
--8<-- "guides/fastapi/testing-endpoints/001/domain.py:alice"
```

```python title="tests/api/test_create_order.py"
--8<-- "guides/fastapi/testing-endpoints/001/domain.py:seed-fixture-test"
```

### Authenticated request fixture

For endpoints behind authentication:

```python
--8<-- "guides/fastapi/testing-endpoints/001/domain.py:auth-client"
```

### Response assertion helpers

For repeated response shape checks:

```python
--8<-- "guides/fastapi/testing-endpoints/001/domain.py:assert-helper"
```

## Multi-domain applications

When your application has multiple bounded contexts, the middleware maps
URL prefixes to domains. Tests create separate clients or use the same
client with different URL paths:

```python title="identity/__init__.py"
--8<-- "guides/fastapi/testing-endpoints/002/identity/domain.py:domain"
```

```python title="ordering/__init__.py"
--8<-- "guides/fastapi/testing-endpoints/002/ordering/domain.py:domain"
```

```python title="myapp/api.py"
# fragment
--8<-- "guides/fastapi/testing-endpoints/002/app.py:api-imports"
--8<-- "guides/fastapi/testing-endpoints/002/app.py:api"
```

```python title="tests/api/conftest.py"
--8<-- "guides/fastapi/testing-endpoints/002/app.py:conftest-imports"
--8<-- "guides/fastapi/testing-endpoints/002/app.py:conftest"
```

Each request path activates the correct domain context automatically. The test
makes requests, and the middleware does the rest.

## Keeping endpoints thin

The Proteanic way is to keep endpoints as thin adapters. When you write complex
test setups or test business logic through HTTP, move that logic out of the
endpoint and into the domain:

| If your endpoint... | Move it to... |
|---------------------|---------------|
| Validates business rules | Aggregate invariants |
| Orchestrates multiple steps | Command handler |
| Queries and transforms data | Projection + projector |
| Catches and maps exceptions | `register_exception_handlers` |

When endpoints are thin, endpoint tests become thin too. You write most of your
tests as [domain model tests](../testing/domain-model-tests.md) and
[application tests](../testing/application-tests.md). The endpoint tests are
the last check that the HTTP layer passes requests to the domain and returns
its responses.

## Checklist

Before shipping endpoint tests, verify:

- [ ] `command_processing` and `event_processing` are set to `"sync"`
  in your test configuration
- [ ] `DomainContextMiddleware` is configured on the app so `current_domain`
  resolves correctly
- [ ] `register_exception_handlers` is called so domain exceptions map
  to HTTP status codes
- [ ] Each test seeds its own data, no shared mutable state between tests
- [ ] `DomainFixture.domain_context()` resets all data after each test
  (via the `_ctx` autouse fixture)

## Next steps

- [FastAPI Integration](./index.md): Middleware and exception handler
  reference
- [Fixtures and Patterns](../testing/fixtures-and-patterns.md): Reusable
  test recipes for Protean projects
- [Application Tests](../testing/application-tests.md): BDD-style tests
  for command and event handler logic
