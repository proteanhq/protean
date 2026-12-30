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

## How Protean Supports This

### An abstract audit base

```
from datetime import datetime

from protean import Aggregate, Domain
from protean.fields import auto, field, timestamp

domain = Domain()


class Audited(Aggregate, abstract=True, auto_add_id_field=False):
    created_at: datetime = timestamp(on="create")  # set once, when built
    updated_at: datetime = timestamp(on="save")  # set when built and on every save
    created_by: str | None = field(max_length=50, default=None)
    updated_by: str | None = field(max_length=50, default=None)


type ArticleId = str


class Article(Audited, Aggregate):
    article_id: ArticleId = auto(identifier=True)
    title: str | None = field(max_length=200, default=None)
    body: str | None = field(max_length=5000, default=None)

    def retitle(self, title: str) -> None:
        self.title = title
```

Protean sets both fields from the domain clock when it builds the article, so an unsaved article already holds the time it was built. Each save sets `updated_at` to the clock time again. `created_at` keeps its first value. A repository load keeps the stored values.

### A pre-persist enricher for the acting user

Register a callback that stamps the audit users just before an aggregate is saved. It **mutates the aggregate in place** (unlike event/command enrichers, which return metadata), and it runs on both create and update:

```
from protean.utils.globals import g


@domain.aggregate_enricher
def stamp_audit_user(aggregate):
    if not hasattr(aggregate, "updated_by"):  # an aggregate without audit fields
        return
    user = g.get("current_user")
    aggregate.updated_by = user
    if aggregate.state_.is_new:  # set once, on create; preserved after
        aggregate.created_by = user
```

Setting `created_by` only when the aggregate is new keeps it stable across later updates, even when the create ran with no user. `updated_by` refreshes every time. The enricher runs each time a repository saves an aggregate to a database. Event-sourced aggregates are stored as events, so the enricher never runs for them. It never runs for the records Protean saves for itself, such as outbox rows. The `hasattr` check skips any aggregate without audit fields.

### Supplying the acting user

The enricher reads `current_user` from the domain context, so set it where a request enters your application (an HTTP middleware, a CLI entry point, a worker):

```
def publish_hello():
    with domain.domain_context(current_user="alice"):
        repo = domain.repository_for(Article)
        repo.add(Article(title="Hello", body="..."))
```

## Applying the Pattern

Create and update, end to end:

```
def create_then_update():
    # Create, as "alice"
    with domain.domain_context(current_user="alice"):
        repo = domain.repository_for(Article)
        article = Article(title="Draft", body="...")
        repo.add(article)
        article_id = article.article_id

    stored = domain.repository_for(Article).get(article_id)
    # stored.created_at and stored.updated_at are set
    # stored.created_by == stored.updated_by == "alice"

    # Update, as "bob"
    with domain.domain_context(current_user="bob"):
        repo = domain.repository_for(Article)
        article = repo.get(article_id)
        article.retitle("Published")
        repo.add(article)

    final = domain.repository_for(Article).get(article_id)
    # final.created_at unchanged; final.updated_at advanced
    # final.created_by == "alice"; final.updated_by == "bob"
    return stored, final
```

## Where it applies

Protean refreshes `timestamp(on="save")` fields and runs the enricher on the `repository.add()` → save path (the same place Protean manages aggregate versions). To change an aggregate, load it, call a behaviour method, and save it with `repository.add()`, as the round trip above does. Two notes:

- **Bulk / raw updates**: `DAO.update()` and `QuerySet.update()` are deprecated and emit `RemovedInProtean020Warning` (see the [deprecation warning](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/#update)). They save each matched aggregate through the same path, so they refresh and enrich like a save. When you need a raw write that must *not* touch audit fields (e.g. a data backfill), pass `apply_hooks=False` to the DAO's `save()`. It skips the refresh and the enrichers (optimistic-concurrency version management still applies). See [ADR-0022](https://docs.proteanhq.com/dev/adr/0022-pre-persist-aggregate-enricher/index.md).
- **Event-sourced aggregates**: The `timestamp()` fields of an event-sourced aggregate and its entities take the applied event's `headers.time`, and the constructor raises `TypeError` for them. See [timestamp](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#timestamp) for the rules. Record who acted *in the events* themselves (see [Message Enrichment](https://docs.proteanhq.com/dev/guides/domain-behavior/message-enrichment/index.md) for event-level metadata). The enricher in this recipe runs on state-based (DDD/CQRS) aggregates.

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
- [Message Enrichment](https://docs.proteanhq.com/dev/guides/domain-behavior/message-enrichment/#aggregate-pre-persist-enrichers): The aggregate enricher alongside event/command enrichers
- [Multi-Tenancy](https://docs.proteanhq.com/dev/patterns/multi-tenancy/index.md): The same context-propagation approach applied to tenant isolation
