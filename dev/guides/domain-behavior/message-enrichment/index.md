# Message Enrichment

CQRS ES

Here is how to add metadata, such as the current user or tenant, to every event and command, and how to stamp audit fields on an aggregate before a save. To learn where the metadata is kept, see [Message metadata](https://docs.proteanhq.com/dev/concepts/building-blocks/events/#enrichers-add-metadata-of-your-own).

## Add metadata to every event

Write a function that takes the event and the aggregate that raises it. Return a `dict` of values that JSON can hold. Register the function with `domain.register_event_enricher()`:

```
from protean.utils.globals import g


def get_current_user():
    return g.get("current_user")


def get_current_tenant_id():
    return g.get("tenant_id")


# Functional registration
def add_user_context(event, aggregate):
    """Enrich every event with the current user."""
    user = get_current_user()
    return {
        "user_id": user.id if user else "system",
        "tenant_id": get_current_tenant_id(),
    }


domain.register_event_enricher(add_user_context)
```

Use this method for an enricher that you define in a separate module or register conditionally. In the module that creates the domain, you can use the `@domain.event_enricher` decorator:

```
def get_client_ip():
    return g.get("client_ip")


# Decorator registration
@domain.event_enricher
def add_audit_context(event, aggregate):
    return {"ip_address": get_client_ip()}
```

Read request values from Protean's `g`, as the helpers `get_current_user()` and `get_client_ip()` do here. An enricher runs inside `raise_()` for every event, so make no database or network call in it.

Protean calls the enrichers in the order you register them. When two enrichers set the same key, the later one wins:

```
@domain.event_enricher
def add_user(event, aggregate):
    return {"source": "user-enricher", "user_id": "u-123"}


@domain.event_enricher
def add_tenant(event, aggregate):
    return {"source": "tenant-enricher", "tenant_id": "t-456"}


# Result: {"source": "tenant-enricher", "user_id": "u-123", "tenant_id": "t-456"}
```

An enricher also runs for each [fact event](https://docs.proteanhq.com/dev/guides/domain-definition/events/#fact-events). The register_event_enricher reference says what happens when an enricher raises or returns nothing.

## Add metadata to every command

A command enricher takes only the command. Protean calls it inside `domain.process()`, before the handler runs:

```
def get_request_id():
    return g.get("request_id")


@domain.command_enricher
def add_request_context(command):
    return {
        "request_id": get_request_id(),
        "ip_address": get_client_ip(),
    }
```

`domain.register_command_enricher()` registers a function without the decorator.

## Read the metadata

Read the values from the event's `_metadata.extensions`:

```
def show_extensions(user):
    user.register()
    event = user._events[0]
    print(event._metadata.extensions)
    # {"user_id": "u-123", "tenant_id": "acme-corp", "ip_address": "10.0.0.1"}
```

The event store saves them with the event, and a message read back holds the same values:

```
from protean.utils.eventing import Message


def round_trip(event):
    message = Message.from_domain_object(event)
    msg_dict = message.to_dict()
    print(msg_dict["metadata"]["extensions"])
    # {"user_id": "u-123", "tenant_id": "acme-corp", "ip_address": "10.0.0.1"}

    # Deserialize back
    restored = Message.deserialize(msg_dict)
    assert restored.metadata is not None
    print(restored.metadata.extensions)
    # {"user_id": "u-123", "tenant_id": "acme-corp", "ip_address": "10.0.0.1"}
```

### Use the metadata in a handler

A handler reads the values from `g.message_in_context`, the message it is handling. In this domain, two event enrichers add `tenant_id`, `user_id` and `request_id`:

```
import datetime
from typing import Any

from protean import (
    Aggregate,
    Domain,
    Event,
    EventHandler,
    Projection,
    Projector,
    handle,
)
from protean.fields import auto, field
from protean.utils.globals import current_domain, g

domain = Domain(name="SaasApp")


@domain.event_enricher
def enrich_event_with_tenant(event, aggregate):
    return {"tenant_id": getattr(g, "tenant_id", None)}


@domain.event_enricher
def enrich_event_with_audit(event, aggregate):
    return {
        "user_id": getattr(g, "user_id", None),
        "request_id": getattr(g, "request_id", None),
    }


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    items: list[dict[str, Any]] = field(default_factory=list)

    def place(self) -> None:
        self.raise_(OrderPlaced(order_id=self.order_id, items=self.items))


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    items: list[dict[str, Any]]
```

This handler belongs to `Inventory` and handles an `Order` event, so it sets `stream_category` to the order stream:

```
class Inventory(Aggregate):
    product_id: str = auto(identifier=True)
    reservations: list[dict[str, Any]] = field(default_factory=list)

    def reserve(self, order_id: str, quantity: int, tenant_id: str) -> None:
        self.reservations = [
            *self.reservations,
            {"order_id": order_id, "quantity": quantity, "tenant_id": tenant_id},
        ]


class InventoryEventHandler(
    EventHandler,
    part_of=Inventory,
    stream_category="saasapp::order",
):
    @handle(OrderPlaced)
    def reserve_stock(self, event: OrderPlaced):
        # Access enriched metadata from the message in context
        tenant_id = g.message_in_context.metadata.extensions.get("tenant_id")

        repo = current_domain.repository_for(Inventory)
        for item in event.items:
            inventory = repo.get(item["product_id"])
            inventory.reserve(
                order_id=event.order_id,
                quantity=item["quantity"],
                tenant_id=tenant_id,  # Pass to domain logic if needed
            )
            repo.add(inventory)
```

This projector records who placed each order:

```
class OrderAuditProjection(Projection):
    order_id: OrderId = auto(identifier=True)
    action: str
    performed_by: str | None = None
    request_id: str | None = None
    tenant_id: str | None = None
    timestamp: datetime.datetime | None = None


class OrderAuditProjector(
    Projector,
    projector_for=OrderAuditProjection,
    aggregates=[Order],
):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        extensions = g.message_in_context.metadata.extensions

        repo = current_domain.repository_for(OrderAuditProjection)
        repo.add(
            OrderAuditProjection(
                order_id=event.order_id,
                action="placed",
                performed_by=extensions.get("user_id") or "unknown",
                request_id=extensions.get("request_id"),
                tenant_id=extensions.get("tenant_id"),
                timestamp=g.message_in_context.metadata.headers.time,
            )
        )
```

Protean can deliver an event more than once. A repeated `OrderPlaced` makes this handler reserve the stock again, and makes this projector raise `ValidationError` because the record exists. [Idempotent Event Handlers](https://docs.proteanhq.com/dev/patterns/idempotent-event-handlers/index.md) shows how to make a handler safe to run again.

## Test an enricher

Set the values on the domain context, raise an event, and read its extensions:

```
type UserId = str


class UserRegistered(Event, part_of="User"):
    user_id: UserId
    email: str


class User(Aggregate):
    user_id: UserId = auto(identifier=True)
    email: str

    def register(self):
        self.raise_(UserRegistered(user_id=self.user_id, email=self.email))




def test_events_carry_the_tenant():
    with domain.domain_context(tenant_id="acme-corp"):
        user = User(email="jane@example.com")
        user.register()

    extensions = user._events[0]._metadata.extensions
    assert extensions["tenant_id"] == "acme-corp"
```

## Stamp fields on an aggregate before a save

This example keeps four audit fields on an aggregate: when it was created and last saved, and which user did each. [Track Audit and Lifecycle Fields](https://docs.proteanhq.com/dev/patterns/track-audit-fields/index.md) gives the reasons for this design.

### Declare the audit fields on a base class

Put the fields on an abstract aggregate, and inherit it in each aggregate that needs them:

```
from datetime import datetime

from protean import Aggregate, Domain
from protean.fields import auto, field, timestamp

domain = Domain()


class Audited(Aggregate, abstract=True, auto_add_id_field=False):
    created_at: datetime = timestamp(on="create")  # set once, when built
    updated_at: datetime = timestamp(on="save")  # when built and when a change is saved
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

Protean sets both timestamps from the domain clock when it builds the article. Each save that writes a change sets `updated_at` to the clock time again, and `created_at` keeps its first value. A repository load keeps the stored values.

### Register an aggregate enricher

An aggregate enricher sets the two user fields. It changes the aggregate in place and returns nothing:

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

The enricher sets `created_by` only when the aggregate is new. A later update never changes it, even when the create ran with no user. Each save that writes a change sets `updated_by`.

The enricher runs for every aggregate in the domain that is not event-sourced. This one skips an aggregate without an `updated_by` field. It never runs for the records that Protean saves for itself, such as outbox rows.

Set only audit and lifecycle fields here. Change business state and raise events in the aggregate's own methods. The register_aggregate_enricher reference lists the saves that run an enricher and the checks that follow it.

### Put the current user on the context

The enricher reads `current_user` from the domain context. Set it where a request enters your application, such as an HTTP middleware, a command-line entry point or a worker:

```
def publish_hello():
    with domain.domain_context(current_user="alice"):
        repo = domain.repository_for(Article)
        repo.add(Article(title="Hello", body="..."))
```

### Check a create and an update

Create the article as one user and update it as another. The comments give the values to expect:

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

______________________________________________________________________

See also

**Related guides:**

- [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md): Trace causal chains in code, HTTP headers, OTEL spans, the Observatory and logs
- [Raising Events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/index.md): How aggregates raise domain events
- [Commands](https://docs.proteanhq.com/dev/guides/change-state/commands/index.md): Command processing via `domain.process()`
