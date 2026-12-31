# Isolate Tenants by Row

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

In row-level multi-tenancy, all tenants share the same tables and each row
stores its `tenant_id`. You set the tenant once per request, and Protean carries
it to every async handler of an event or a command. A subscriber to a broker
stream does not receive it. See
[Multi-Tenancy in Event-Driven Systems](../../patterns/multi-tenancy.md) for the
reasons, the anti-patterns, and the other isolation strategies.

---

## Set the tenant in middleware

Every request arrives with a tenant identifier, from an auth token, a request
header, a subdomain, or an API key. Extract it early and store it in `g`:

```python
--8<-- "guides/domain-behavior/multi-tenancy/001/domain.py:middleware"
```

From this point forward, any code running in this request can access
`g.tenant_id`.

`g` exists only inside a domain context, so `TenantMiddleware` must run inside
Protean's `DomainContextMiddleware`, which pushes a domain context for each
request. You add both to the app after you define the domain.

## Register enrichers

Enrichers automatically inject `g.tenant_id` into every event and command's
`metadata.extensions`. Register them during domain setup:

```python
--8<-- "guides/domain-behavior/multi-tenancy/001/domain.py:domain"
```

Now every event raised by any aggregate automatically carries `tenant_id` in
its metadata, without the aggregate knowing about tenants.

## Add the middleware to the app

Starlette runs the middleware added last first, so add `TenantMiddleware` before
`DomainContextMiddleware`:

```python
# fragment
--8<-- "guides/domain-behavior/multi-tenancy/001/domain.py:app"
```

The endpoint reads `g.tenant_id` and stores it on the new order. The next
section defines `Order`.

## Store the tenant on aggregates

The `tenant_id` field on aggregates is a **domain modeling decision**. It's how
you ensure data belongs to the right tenant:

```python
--8<-- "guides/domain-behavior/multi-tenancy/001/domain.py:aggregate"
```

`place()` does not mention tenants. The tenant enricher writes the tenant ID
into `metadata.extensions`. The aggregate's `tenant_id` field is for storage and
query filtering. Set it once when you create the aggregate, and never change it
in a business method.

## Filter queries by tenant

Every repository query should include the tenant filter. This is the
developer's responsibility. Protean does not auto-inject query filters.
`find_by` takes field values as keyword arguments. `find` takes a `Q`
expression:

```python
--8<-- "guides/domain-behavior/multi-tenancy/001/domain.py:queries"
```

!!! warning "No automatic query scoping"
    Protean does not automatically add `tenant_id` filters to queries. Every
    repository call must explicitly include the tenant filter. This is a
    conscious design choice. Automatic scoping hides behavior and makes
    debugging harder. The developer is responsible for correct filtering.

    If you want a convenience wrapper, create a base class or helper. The
    helper below returns a query that is already filtered to the current
    tenant, so callers can add more filters, such as
    `tenant_query(Order).filter(status="placed").all()`:

    ```python
    --8<-- "guides/domain-behavior/multi-tenancy/001/domain.py:tenant_query"
    ```

## Read the tenant in async handlers

When the server processes async events, it propagates `metadata.extensions`
into `g` automatically. Handlers see the same `g.tenant_id` that was present
in the original request:

```python
--8<-- "guides/domain-behavior/multi-tenancy/001/domain.py:handler"
```

A handler can also read the extensions directly from the message:

```python
--8<-- "guides/domain-behavior/multi-tenancy/001/domain.py:message_tenant"
```

Both approaches work. Using `g.tenant_id` is cleaner when you only need one
value. Using `g.message_in_context.metadata.extensions` is useful when you need
to inspect the full set of enriched metadata.

---

## Follow a request end to end

This is the complete lifecycle of an order placed for the tenant `acme`, in an
application that places orders with a `PlaceOrder` command:

1. **The HTTP request arrives:** `TenantMiddleware` extracts the tenant from the
   auth token and stores `g.tenant_id = "acme"`.
2. **The endpoint calls `domain.process(PlaceOrder(...))`:** The command
   enricher sets the extensions to `{"tenant_id": "acme"}`. Protean writes the
   command to the event store with the extensions, and invokes the command
   handler synchronously or asynchronously.
3. **The command handler creates `Order(tenant_id="acme", ...)`:**
   `order.place()` raises `OrderPlaced`. The event enricher sets the extensions
   to `{"tenant_id": "acme"}`, and the aggregate holds the event in `_events`.
4. **The Unit of Work commits:** Protean saves the order with its `tenant_id`
   column, writes the events to the event store with the extensions in their
   metadata, and creates the outbox records when the domain has an outbox.
5. **The server picks up `OrderPlaced` from the event store:** It reads
   `{"tenant_id": "acme"}` from `metadata.extensions` and creates
   `domain_context(tenant_id="acme")`. Inside the handler, `g.tenant_id` is
   `"acme"`.
6. **`InventoryEventHandler` runs:** It reads `g.tenant_id`, queries the
   repository with the `tenant_id` filter, and updates the inventory of the
   correct tenant.

---

## Test with a tenant

Because enrichers read from `g`, tests that need tenant context must set it up.
Tests that only care about business logic can ignore tenants. Without a tenant
in `g`, enrichers produce `None` values, which do no harm:

```python
--8<-- "guides/domain-behavior/multi-tenancy/001/domain.py:tests"
```

To test an async handler, raise the event under a tenant context, build a
message from it, and hand the message to the engine. The message carries the
tenant in `metadata.extensions`, and the engine restores it into `g` before the
handler runs:

```python
--8<-- "guides/domain-behavior/multi-tenancy/001/domain.py:handler_test"
```
