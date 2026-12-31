# Multi-Tenancy in Event-Driven Systems

CQRS Event Sourcing DDD

## The Problem

Multi-tenant SaaS applications serve many customers from a single deployment. Every request, every command, every event, and every query must be scoped to a tenant. Miss one filter and you have a data leak. Forget to propagate tenant context through an async pipeline and a background handler runs without a tenant, unable to tell which tenant's data it should touch.

In a traditional request-response application, tenant isolation is relatively straightforward: extract the tenant from the auth token, add a WHERE clause to every query, done. But event-driven architectures introduce a new challenge: **the request context is gone by the time async handlers process the event.**

Consider the flow:

```
1. HTTP request arrives with tenant_id="acme"
2. Command handler creates an Order, raises OrderPlaced
3. UoW commits, event written to event store
4. Response sent, request context destroyed
   ...
5. Server picks up OrderPlaced from event store
6. Event handler runs -- but what is the tenant?
```

Between steps 4 and 5, the original request context (and its tenant identity) no longer exists. The event handler needs to know which tenant the order belongs to, but the event payload should not carry infrastructure concerns like tenant IDs. That would pollute the domain model.

**Tenant context is a cross-cutting infrastructure concern. It must stay available from synchronous request handling through asynchronous event processing, and it must stay out of the domain model.**

There are three classic approaches to multi-tenant data isolation:

| Strategy                | How It Works                                                 | Isolation | Complexity |
| ----------------------- | ------------------------------------------------------------ | --------- | ---------- |
| **Row-level**           | All tenants share tables; every row has a `tenant_id` column | Lowest    | Lowest     |
| **Schema-per-tenant**   | Each tenant gets a separate database schema (PostgreSQL)     | Medium    | Medium     |
| **Database-per-tenant** | Each tenant gets a separate database instance                | Highest   | Highest    |

**Row-level isolation** is the natural fit for Protean today. It works with every adapter (memory, SQLAlchemy, Elasticsearch), requires no infrastructure changes, and scales to thousands of tenants. The `tenant_id` is a regular field on your aggregates. Protean's existing primitives (`g`, enrichers, `metadata.extensions`) propagate the tenant context end-to-end.

Schema-per-tenant and database-per-tenant are covered [later in this document](#beyond-row-level-schema-per-tenant) as future directions.

______________________________________________________________________

## The Pattern

Row-level multi-tenancy in Protean uses four existing primitives wired together:

1. **`g` (global context)** stores the tenant ID for the duration of a request.
1. **Enrichers** automatically inject `g.tenant_id` into every event and command's `metadata.extensions`.
1. **The server** propagates `metadata.extensions` back into `g` when processing async messages. Restoring the tenant context that was lost between request and handler.
1. **Aggregates** carry `tenant_id` as a regular domain field for query filtering and data integrity.

```
Request Phase                        Async Processing Phase
┌──────────────┐                     ┌──────────────────────┐
│ Middleware    │                     │ Server Engine        │
│  g.tenant_id │                     │  reads extensions    │
│  = "acme"    │                     │  from stored event   │
└──────┬───────┘                     └──────────┬───────────┘
       │                                        │
       ▼                                        ▼
┌──────────────┐                     ┌──────────────────────┐
│ Enricher     │                     │ domain_context(      │
│  extensions: │                     │   tenant_id="acme"   │
│  tenant_id   │ ──── event ──────►  │ )                    │
│  = "acme"    │     store           │                      │
└──────────────┘                     │ g.tenant_id = "acme" │
                                     └──────────┬───────────┘
                                                │
                                                ▼
                                     ┌──────────────────────┐
                                     │ Event Handler        │
                                     │  g.tenant_id         │
                                     │  = "acme" ✓          │
                                     └──────────────────────┘
```

As a result, the enrichers and the server carry tenant context from the original HTTP request, through the event store, to every async handler of an event or a command. None of these handlers has to extract it manually.

______________________________________________________________________

## Applying the Pattern

[Isolate Tenants by Row](https://docs.proteanhq.com/dev/guides/domain-behavior/multi-tenancy/index.md) gives the steps:

- **Middleware:** Store the tenant of each request in `g` in [Set the tenant in middleware](https://docs.proteanhq.com/dev/guides/domain-behavior/multi-tenancy/#set-the-tenant-in-middleware).
- **Enrichers:** Copy the tenant into every event and command in [Register enrichers](https://docs.proteanhq.com/dev/guides/domain-behavior/multi-tenancy/#register-enrichers).
- **App:** Order the two middlewares in [Add the middleware to the app](https://docs.proteanhq.com/dev/guides/domain-behavior/multi-tenancy/#add-the-middleware-to-the-app).
- **Aggregates:** Add the `tenant_id` field in [Store the tenant on aggregates](https://docs.proteanhq.com/dev/guides/domain-behavior/multi-tenancy/#store-the-tenant-on-aggregates).
- **Queries:** Add the tenant filter to every repository call in [Filter queries by tenant](https://docs.proteanhq.com/dev/guides/domain-behavior/multi-tenancy/#filter-queries-by-tenant).
- **Async handlers:** Use the tenant the server restored in [Read the tenant in async handlers](https://docs.proteanhq.com/dev/guides/domain-behavior/multi-tenancy/#read-the-tenant-in-async-handlers).
- **Lifecycle:** Trace the tenant from the HTTP request to the event handler in [Follow a request end to end](https://docs.proteanhq.com/dev/guides/domain-behavior/multi-tenancy/#follow-a-request-end-to-end).
- **Tests:** Set the tenant in `g` for a test in [Test with a tenant](https://docs.proteanhq.com/dev/guides/domain-behavior/multi-tenancy/#test-with-a-tenant).

______________________________________________________________________

## Anti-Patterns

### Putting Tenant ID in Every Event Payload

```
# fragment
# Anti-pattern: tenant_id in the event's business fields
class OrderPlaced(Event, part_of=Order):
    order_id: str
    tenant_id: str  # Infrastructure concern
    total: float | None = None
```

Every event class repeats `tenant_id`. Every `raise_()` call must populate it. The event's schema mixes business facts with infrastructure plumbing.

**Fix:** Use enrichers. Tenant ID belongs in `metadata.extensions`, not in the event payload.

### Forgetting Tenant Filters on Queries

```
# fragment
# Anti-pattern: no tenant filter → cross-tenant data leak
order = repo.get(order_id)
```

This returns the order regardless of which tenant it belongs to. In a multi-tenant system, every query must include the tenant scope.

**Fix:** Always filter by tenant:

```
# fragment
order = repo.find_by(order_id=order_id, tenant_id=g.tenant_id)
```

### Accessing g.tenant_id Inside Aggregate Methods

```
# fragment
# Anti-pattern: aggregate knows about request context
class Order(Aggregate):
    def place(self):
        if g.tenant_id != self.tenant_id:
            # AuthorizationError is an application-defined exception
            raise AuthorizationError("Wrong tenant")
        ...
```

The aggregate now depends on `g`, making it untestable without request context and coupling domain logic to infrastructure.

**Fix:** Perform authorization checks in the handler or middleware, before calling aggregate methods. The aggregate trusts that it was loaded correctly.

______________________________________________________________________

## Beyond Row-Level: Schema-Per-Tenant

Future Direction

Schema-per-tenant requires adapter-level features that are not yet built in Protean. This section describes the strategy and what support would look like. Track progress at [GitHub issue #382](https://github.com/proteanhq/protean/issues/382).

In schema-per-tenant isolation, all tenants share the same PostgreSQL database but each tenant's tables live in a separate schema. This provides stronger isolation than row-level. A misconfigured query cannot accidentally read another tenant's data because the schemas are physically separate.

### How It Works

PostgreSQL schemas are namespaces within a database. By setting `search_path` on a connection, all queries automatically target the correct tenant's tables:

```
SET search_path TO tenant_acme, public;
-- Now "SELECT * FROM orders" reads from tenant_acme.orders
```

### What Protean Provides Today

The SQLAlchemy provider already supports a `schema` parameter in configuration:

```
[databases.default]
provider = "postgresql"
database_uri = "postgresql://localhost/saas_app"
schema = "public"  # Currently static
```

This sets the `MetaData(schema=...)` on the SQLAlchemy engine. But the schema is fixed at provider initialization time. It cannot change per request.

### What Would Need to Change

To support schema-per-tenant, Protean would need:

1. **A provider pool** that lazily creates and caches one provider instance per tenant schema. Today, providers are created once at `domain.init()` and bound to a single schema/engine.
1. **A tenant resolver** that maps `g.tenant_id` to a schema name (or creates the schema on first access for new tenants).
1. **Schema lifecycle management**: Creating schemas for new tenants, running migrations per schema, and cleaning up deprovisioned tenants.

### Conceptual Configuration

```
[databases.default]
provider = "postgresql"
database_uri = "postgresql://localhost/saas_app"

[databases.default.multitenancy]
strategy = "schema"
schema_prefix = "tenant_"  # tenant_acme, tenant_globex, etc.
```

### When to Choose Schema-Per-Tenant

- Regulated industries that require demonstrable data isolation
- Moderate tenant count (tens to low hundreds)
- Need stronger isolation than row-level but not full database separation
- PostgreSQL is the primary database

______________________________________________________________________

## Beyond Row-Level: Database-Per-Tenant

Future Direction

Database-per-tenant requires adapter-level features that are not yet built in Protean. This section describes the strategy and what support would look like. Track progress at [GitHub issue #382](https://github.com/proteanhq/protean/issues/382).

In database-per-tenant isolation, each tenant gets their own database instance (or at least their own logical database). This provides the strongest isolation -- separate connections, separate credentials, separate backup schedules.

### How It Works

Each tenant maps to a different connection URI. The application must route requests to the correct database based on the tenant:

```
tenant "acme"   → postgresql://db-acme.internal/acme_db
tenant "globex" → postgresql://db-globex.internal/globex_db
```

### What Would Need to Change

Database-per-tenant has the same fundamental gap as schema-per-tenant: Protean's providers are created once at `domain.init()` with a fixed connection URI. To support this strategy, Protean would need:

1. **A `MultiTenantProviderProxy`** that wraps the provider interface and routes `get_session()` calls to tenant-specific provider instances.
1. **Lazy provider creation** with connection pooling per tenant. Creating a SQLAlchemy engine per tenant is expensive. The proxy would cache and manage the lifecycle of these engines.
1. **A tenant database resolver**: A callable that maps `g.tenant_id` to a connection URI. This is always application-specific.

### Conceptual Configuration

```
[databases.default]
provider = "postgresql"
# No database_uri here -- resolved dynamically

[databases.default.multitenancy]
strategy = "database"
resolver = "myapp.tenancy.resolve_database_uri"
pool_size_per_tenant = 2
max_tenants_cached = 100
```

### When to Choose Database-Per-Tenant

- Compliance requirements mandate physical data separation
- Tenants have wildly different scale (dedicated resources per tenant)
- Per-tenant backup and restore is a requirement
- Small number of high-value tenants (enterprise B2B)

______________________________________________________________________

## Choosing a Strategy

| Dimension                | Row-Level                           | Schema-Per-Tenant                | Database-Per-Tenant                 |
| ------------------------ | ----------------------------------- | -------------------------------- | ----------------------------------- |
| **Data isolation**       | Logical (application-enforced)      | Physical (schema boundary)       | Physical (database boundary)        |
| **Protean support**      | Full (available today)              | Future (adapter-level)           | Future (adapter-level)              |
| **Tenant count**         | Thousands+                          | Tens to hundreds                 | Tens                                |
| **Operational cost**     | Lowest                              | Medium                           | Highest                             |
| **Migration complexity** | One set of migrations               | Per-schema migrations            | Per-database migrations             |
| **Query risk**           | Missing filter → data leak          | Wrong schema → empty results     | Wrong connection → connection error |
| **Cross-tenant queries** | Easy (same tables)                  | Possible (schema-qualified)      | Hard (cross-database joins)         |
| **Compliance**           | May not satisfy strict requirements | Satisfies most regulations       | Satisfies all requirements          |
| **Noisy neighbor**       | Shared resources                    | Shared database, separate tables | Fully isolated                      |

**Start with row-level isolation.** It works today, scales well, and covers the vast majority of SaaS applications. Move to schema-per-tenant or database-per-tenant only when compliance, isolation, or operational requirements demand it.

______________________________________________________________________

## Summary

| Aspect                            | How Protean Handles It                                         |
| --------------------------------- | -------------------------------------------------------------- |
| Store tenant context              | `g.tenant_id` via middleware                                   |
| Propagate through events/commands | Enrichers → `metadata.extensions`                              |
| Restore in async handlers         | Server propagates extensions back to `g`                       |
| Data isolation                    | `tenant_id` field on aggregates, explicit query filters        |
| Domain model purity               | Business payload clean; tenant in extensions                   |
| Testing                           | Set `g.tenant_id` in test; enrichers produce `None` without it |

Tenant identity is a cross-cutting concern. Messages carry it in `metadata.extensions` and never in event payloads. Enrichers inject it automatically from ambient context. The server restores it during async processing. The domain model carries `tenant_id` as a field for data integrity, but domain logic never reaches into `g` itself.

______________________________________________________________________

Related reading

**Patterns:**

- [Message Enrichment](https://docs.proteanhq.com/dev/patterns/message-enrichment/index.md): The enricher mechanism that powers tenant context propagation.
- [Message Tracing](https://docs.proteanhq.com/dev/patterns/message-tracing/index.md): Correlation and causation IDs for end-to-end traceability.

**Guides:**

- [Isolate Tenants by Row](https://docs.proteanhq.com/dev/guides/domain-behavior/multi-tenancy/index.md): Setting up row-level tenancy step by step.
- [Message Enrichment](https://docs.proteanhq.com/dev/guides/domain-behavior/message-enrichment/index.md): Setting up enrichers step by step.
- [Raising Events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/index.md): How events are raised and enriched.
