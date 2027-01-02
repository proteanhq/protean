# Track Audit and Lifecycle Fields

CQRS

## The Problem

Almost every persisted aggregate needs four cross-cutting fields:

- `created_at` / `updated_at`. When the aggregate was built and last saved.
- `created_by` / `updated_by`, which user made those changes.

These fields have nothing to do with the aggregate's business rules. If you leave them to each aggregate, you write the same code in every aggregate: you set `updated_at = now()` at the top of every mutating method, and you pass the current user into the domain by hand. Miss one method and the audit trail is quietly wrong.

The two halves of the problem are different in nature. Timestamps are a pure function of *when* the aggregate is built and saved. Audit users are a function of *who* is acting. Context the aggregate should not have to know about. Protean solves each with the mechanism that fits it.

## The Pattern

Put the cross-cutting fields on an **abstract base aggregate** and inherit it. Let the framework fill them in:

- Timestamps are **declarative**: `timestamp(on="create")` and `timestamp(on="save")` declare the `datetime` fields.
- Audit users come from a **pre-persist enricher** that reads the acting user from the domain context and stamps them just before the save.

The base aggregate and the enricher supply the audit fields, so the aggregate's own code contains only its business behavior.

## Applying the Pattern

[Stamp fields on an aggregate before a save](https://docs.proteanhq.com/dev/guides/domain-behavior/message-enrichment/#aggregate-pre-persist-enrichers) gives the steps: the base class, the enricher, the acting user, and a create and an update.

## Where it applies

Protean refreshes `timestamp(on="save")` fields and runs the enricher on the `repository.add()` → save path (the same place Protean manages aggregate versions). To change an aggregate, load it, call a behaviour method, and save it with `repository.add()`. Two notes:

- **Bulk / raw updates**: `DAO.update()` and `QuerySet.update()` are deprecated and emit `RemovedInProtean020Warning` (see the [deprecation warning](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/#update)). They save each matched aggregate through the same path, so they refresh and enrich like a save. When you need a raw write that must *not* touch audit fields (e.g. a data backfill), pass `apply_hooks=False` to the DAO's `save()`. It skips the refresh and the enrichers (optimistic-concurrency version management still applies). See [ADR-0022](https://docs.proteanhq.com/dev/adr/0022-pre-persist-aggregate-enricher/index.md).
- **Event-sourced aggregates**: The `timestamp()` fields of an event-sourced aggregate and its entities take the applied event's `headers.time`, and the constructor raises `TypeError` for them. See [timestamp](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#timestamp) for the rules. Record who acted *in the events* themselves (see [Message Enrichment](https://docs.proteanhq.com/dev/guides/domain-behavior/message-enrichment/index.md) for event-level metadata). The enricher runs on state-based (DDD/CQRS) aggregates only.

## Anti-Patterns

### Stamping in every mutator

You can set `updated_at = utc_now()` at the top of each business method, but the one method that forgets it leaves a stale timestamp. With this approach, there is no single place to audit. `timestamp(on="save")` removes the need entirely.

### Overloading the enricher with business logic

The pre-persist enricher *can* mutate any field or raise an exception. Keep it to cross-cutting lifecycle/audit metadata. Business state changes belong in the aggregate's own named methods, where they can raise events and be tested in isolation.

### Modeling the acting user inside the domain

The framework supplies the *hook* and the *stamping mechanism*, not a user model. `created_by`/`updated_by` are whatever your application puts on the context: a user id, a username, a service name. Keep the identity concern in your application layer.

______________________________________________________________________

See also

- [Simple Fields, timestamp](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#timestamp): The `timestamp()` reference
- [Message Enrichment](https://docs.proteanhq.com/dev/guides/domain-behavior/message-enrichment/#aggregate-pre-persist-enrichers): The steps for this pattern, and the event and command enrichers
- [Multi-Tenancy](https://docs.proteanhq.com/dev/patterns/multi-tenancy/index.md): The same context-propagation approach applied to tenant isolation
