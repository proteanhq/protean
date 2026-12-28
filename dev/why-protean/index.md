# Why Protean?

You work out the model on a whiteboard: aggregates, events, bounded contexts. Then you open your editor and the code stops matching the drawing. The ORM wants tables, so the aggregate becomes rows. Validation is something you remember to call. Infrastructure details work their way into the business logic. A few months later the drawing and the code describe different systems.

Protean starts somewhere else: **your domain model is the architecture.** You write it in Python as you drew it, and the framework takes care of the rest.

Four capabilities make that work.

______________________________________________________________________

## 1. The always-valid domain

In most frameworks, validation is something you opt into. You call `validate()`, `clean()`, or `is_valid()`, and between those calls your objects can hold any state at all. Miss a check and invalid data spreads quietly.

Protean checks validity continuously. **Domain objects are always valid, or they don't exist.** Every field assignment triggers validation of field constraints, value object invariants, and aggregate business rules, on every change, rolled back on failure.

```
# fragment
class Order(Aggregate):
    customer_id: Identifier(required=True)
    status: String(max_length=20, default="draft")
    items = HasMany("OrderItem")

    @invariant.post
    def must_have_items_when_placed(self):
        if self.status != "draft" and not self.items:
            raise ValidationError({"items": ["Order must have at least one item"]})


class OrderItem(Entity, part_of=Order):
    product_id: Identifier(required=True)
    quantity: Integer(min_value=1, default=1)
```

```
>>> # Rejected immediately, so no invalid state is possible
>>> order = Order(customer_id="cust-1", status="confirmed")
Traceback (most recent call last):
  ...
protean.exceptions.ValidationError: {'items': ['Order must have at least one item']}
```

Four layers of validation work together:

| Layer                   | What it catches                               | Where it is declared  |
| ----------------------- | --------------------------------------------- | --------------------- |
| Field constraints       | Types, ranges, required-ness                  | Field declarations    |
| Value object invariants | Format rules, concept-level validity          | Value objects         |
| Aggregate invariants    | Business rules, cross-field consistency       | Aggregates            |
| Handler guards          | Authorization, context, cross-aggregate rules | Handlers and services |

You write no `validate()` calls, and there is no window between method calls in which an object can be invalid. The aggregate refuses changes that violate its rules. The one exception is an `atomic_change` block: Protean suspends the invariant checks inside the block and runs them when the block exits. See [Batching changes with `atomic_change`](https://docs.proteanhq.com/dev/concepts/philosophy/always-valid/#batching-changes-with-atomic_change).

[The Always-Valid Domain](https://docs.proteanhq.com/dev/concepts/philosophy/always-valid/index.md)

______________________________________________________________________

## 2. Progressive architecture

Ambitious systems rarely arrive fully formed, and you do not need to decide your final architecture on day one. You add CQRS or event sourcing to each aggregate where you need it. An early prototype grows into the product instead of being rewritten.

**Start with an aggregate, then commands and handlers.** The aggregate holds the business rules. A command carries a request to change it, and a command handler loads the aggregate, calls it and saves it. The [quickstart](https://docs.proteanhq.com/dev/guides/getting-started/quickstart/index.md) and the [tutorial](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/index.md) follow this order.

```
# fragment
class Post(Aggregate):
    title: String(max_length=100, required=True)
    body: Text(required=True)
    status: String(max_length=20, default="DRAFT")

    def publish(self):
        self.status = "PUBLISHED"


class PublishPost(Command, part_of=Post):
    post_id: Identifier(required=True)


class PostCommandHandler(CommandHandler, part_of=Post):
    @handle(PublishPost)
    def publish(self, command: PublishPost):
        repo = current_domain.repository_for(Post)
        post = repo.get(command.post_id)
        post.publish()
        repo.add(post)
```

An application that needs no commands can call the aggregate from an application service instead. The [Domain-Driven Design path](https://docs.proteanhq.com/dev/guides/pathways/ddd/index.md) uses that form.

```
# fragment
class PostService(ApplicationService, part_of=Post):
    @use_case
    def create_post(self, title: str, body: str) -> str:
        post = Post(title=title, body=body)
        current_domain.repository_for(Post).add(post)
        return post.id
```

**Add projections when reads need their own model.** When one aggregate needs read-optimized views, add projections and projectors for that aggregate alone. The other aggregates stay as they are.

**Adopt event sourcing where it matters.** For aggregates that need a full audit trail, temporal queries, or complex state reconstruction, make that aggregate event-sourced. An aggregate that already holds data needs a data migration to switch, as [Migration strategies](https://docs.proteanhq.com/dev/concepts/architecture/architecture-decision/#migration-strategies) describes.

```
# fragment
class AccountOpened(Event, part_of="Account"):
    account_id: Identifier(required=True)


class Deposited(Event, part_of="Account"):
    amount: Float(required=True)


class Account(Aggregate, event_sourced=True):
    balance: Float(default=0.0)

    @apply
    def opened(self, event: AccountOpened):
        self.id = event.account_id

    @apply
    def deposited(self, event: Deposited):
        self.balance += event.amount
```

You can mix these. One aggregate uses an application service, another uses commands and projections, and a third is event-sourced, all in the same domain, the same codebase, and the same test suite.

[Choose a Path](https://docs.proteanhq.com/dev/guides/pathways/index.md)

______________________________________________________________________

## 3. The domain compiler

Most frameworks treat your domain classes as configuration for database tables or API schemas. Protean treats them as a **complete, inspectable specification** of your system.

When you define aggregates, entities, value objects, commands, events, and handlers, Protean builds an Intermediate Representation (IR). The IR is a portable JSON structure of your whole domain topology: element types, relationships, field schemas, event flows, handler wiring, and cluster boundaries.

This domain has one aggregate and one event:

```
from protean import Aggregate, Domain, Event
from protean.fields import Float, Identifier

domain = Domain(name="Ordering")


class Order(Aggregate):
    customer_id: Identifier(required=True)
    total: Float(required=True)

    def place(self):
        self.raise_(OrderPlaced(order_id=self.id, total=self.total))


class OrderPlaced(Event, part_of=Order):
    order_id: Identifier(required=True)
    total: Float(required=True)
```

`to_ir()` returns the IR of an initialized domain:

```
# fragment
domain.init()
ir = domain.to_ir()
```

This excerpt is part of the entry for `OrderPlaced`:

```
{
  "__type__": "Ordering.OrderPlaced.v1",
  "__version__": 1,
  "element_type": "EVENT",
  "fields": {
    "order_id": {
      "kind": "standard",
      "min_length": 1,
      "required": true,
      "type": "String"
    },
    "total": {
      "kind": "standard",
      "required": true,
      "type": "Float"
    }
  }
}
```

`protean ir diff` compares the domain with an IR you saved earlier. It lists each breaking change and exits with status 1, so a CI job can stop the release. After you remove `total` from `OrderPlaced`, it prints:

```
$ protean ir diff --domain ordering
...
Breaking Changes (1):
  ! Field 'total' removed from EVENT 'ordering.OrderPlaced'
...
```

[Compatibility checking](https://docs.proteanhq.com/dev/guides/compatibility-checking/index.md) shows how to save the IR and run the check in CI.

The IR is what everything else builds on: architecture documentation, API spec generation, contract testing, schema registries, and visual domain exploration. Your domain model is not only runtime code. It is a machine-readable specification that tools can analyze, compare, and generate from.

**What this means for you.** Define your domain once in Python. Derive documentation, API specs, and contracts from it. Detect breaking changes before they ship.

[IR Specification](https://docs.proteanhq.com/dev/reference/ir-specification/index.md)

______________________________________________________________________

## 4. Infrastructure portability

Your domain model should know nothing about databases, message brokers, or caches. In Protean, infrastructure is **configuration**.

Start with no setup at all:

```
domain = Domain()
# In-memory database, in-memory broker, in-memory cache
# No Docker, no services, no configuration files
```

When you are ready for production, change `domain.toml`:

```
[databases.default]
provider = "postgresql"
database_uri = "${DATABASE_URL}"

[brokers.default]
provider = "redis"
URI = "${REDIS_URL}"

[event_store]
provider = "message_db"
database_uri = "${MESSAGE_DB_URL}"
```

Your domain code stays the same. Protean connects your domain elements to the database, broker, and event store you configure. Each of the four ports (database, broker, event store and cache) has an in-memory adapter and adapters for real services. [Adapters](https://docs.proteanhq.com/dev/reference/adapters/index.md) lists them, with the package extra each one needs.

Your domain model tests run in memory in milliseconds, and your CI pipeline needs no Docker services for core logic tests. Moving one aggregate from PostgreSQL to Elasticsearch changes the configuration and leaves the domain code as it is. The data has to be moved to the new store, and the consistency guarantees change with it: Elasticsearch, for example, has no transactions. The [guarantees reference](https://docs.proteanhq.com/dev/reference/guarantees/index.md) states what each store promises.

[Adapters](https://docs.proteanhq.com/dev/reference/adapters/index.md)

______________________________________________________________________

## Built to last

The engineering behind these capabilities:

- A large test suite (**20,000+ tests**, about three lines of test per line of code). See [Quality](https://docs.proteanhq.com/dev/community/quality/index.md) for the current breakdown.
- Every pull request runs the in-memory core suite on **Python 3.12 through 3.15**, plus PostgreSQL, Redis and any adapter the change touches. Every merge to `main` also runs the full adapter suite (PostgreSQL, Redis, Elasticsearch, MessageDB, MSSQL, MySQL, MariaDB, SQLite) on Python 3.15. The nightly run covers every version.
- Zero lint violations, A-grade maintainability, and an average cyclomatic complexity of 3.38.
- [CloudEvents v1.0](https://cloudevents.io/) compliant event serialization, for interoperability with other systems.

[Quality Report](https://docs.proteanhq.com/dev/community/quality/index.md)

______________________________________________________________________

## Related reading

- [Applicability charter](https://docs.proteanhq.com/dev/reference/applicability/index.md): The systems Protean is built for, and the ones it is not.
- [Comparisons](https://docs.proteanhq.com/dev/concepts/comparisons/index.md): How Protean compares with FastAPI and SQLAlchemy, Django, the `eventsourcing` library, KurrentDB, Axon Framework and Marten.
- [Consistency and delivery guarantees](https://docs.proteanhq.com/dev/reference/guarantees/index.md): What Protean promises for each store.
