# Migrating to 0.15

From 0.14 to 0.15

Protean 0.15 is a major release. It rebuilds domain element internals on Pydantic v2, restructures the messaging system, and adds a large set of new capabilities. This guide focuses on what you need to change to upgrade.

**On this page:**

- [Required changes](#required-changes): Changes that break your code if you skip them
  - [Install Pydantic v2](#1-install-pydantic-v2)
  - [Wrap VO lists in a ValueObject descriptor](#2-wrap-vo-lists-in-a-valueobject-descriptor)
  - [Remove extra VO kwargs](#3-remove-extra-kwargs-from-value-object-constructors)
  - [Replace domain.publish()](#4-replace-domainpublish-with-broker-access)
  - [Update Message methods](#5-update-message-class-imports-and-method-names)
  - [Update metadata access](#6-update-message-metadata-access)
  - [Add @apply handlers](#7-add-apply-handlers-for-every-event-sourced-event)
  - [Handle __future__ annotations](#8-handle-from-__future__-import-annotations)
- [Behavioral changes](#behavioral-changes): Won't break, but may surprise
- [Upgrade checklist](#upgrade-checklist): Quick step-by-step
- [What's new](#whats-new): Brief pointers to new features

______________________________________________________________________

## Required changes

These changes break your code if you do not make them.

### 1. Install Pydantic v2

Protean 0.15 requires `pydantic>=2.10,<3.0`.

```
uv add pydantic@">=2.10,<3.0"
# or
pip install "pydantic>=2.10,<3.0"
```

### 2. Wrap VO lists in a `ValueObject` descriptor

`from protean.fields import List` now returns a generic list factory. If you use it to embed Value Object lists, wrap the Value Object class in a `ValueObject` descriptor:

```
# fragment
# Before
from protean.fields import List
items = List(content_type=OrderItem)
```

After:

```
from protean.fields import List, ValueObject


@domain.value_object
class OrderItem:
    sku = String(required=True)
    quantity = Integer(default=1)


@domain.aggregate
class Order:
    items = List(content_type=ValueObject(OrderItem))
```

Generic `List(content_type=String)` usage is unchanged.

### 3. Remove extra kwargs from Value Object constructors

Value Objects now use `extra="forbid"`. Passing unknown keyword arguments raises `ValidationError`:

```
# fragment
# Before: silently ignored. Now raises ValidationError.
address = Address(street="123 Main", city="NYC", extra_field="ignored")
```

After, with `extra_field` removed:

```
@domain.value_object
class Address:
    street = String()
    city = String()


address = Address(street="123 Main", city="NYC")
```

### 4. Replace `domain.publish()` with broker access

`domain.publish()` has been removed.

```
# fragment
# Before
domain.publish("order_events", message_dict)
```

After:

```
def publish_order_event(message_dict):
    domain.brokers["default"].publish("order_events", message_dict)
```

### 5. Update Message class imports and method names

The `Message` class moved from `protean.utils.mixins` to `protean.utils.eventing`. Three methods were renamed:

| 0.14                      | 0.15                              |
| ------------------------- | --------------------------------- |
| `Message.from_dict(d)`    | `Message.deserialize(d)`          |
| `Message.to_object()`     | `Message.to_domain_object()`      |
| `Message.to_message(obj)` | `Message.from_domain_object(obj)` |

`MessageRecord` has been removed, use `Message` directly.

### 6. Update message metadata access

Metadata was a flat object in 0.14. It is now grouped hierarchically:

| 0.14                         | 0.15                                            |
| ---------------------------- | ----------------------------------------------- |
| `msg._metadata.id`           | `msg._metadata.headers.id`                      |
| `msg._metadata.type`         | `msg._metadata.headers.type`                    |
| `msg._metadata.stream`       | `msg._metadata.headers.stream`                  |
| `msg._metadata.timestamp`    | `msg._metadata.headers.time`                    |
| `msg._metadata.fqn`          | `msg._metadata.domain.fqn`                      |
| `msg._metadata.kind`         | `msg._metadata.domain.kind`                     |
| `msg._metadata.payload_hash` | Removed (use `msg._metadata.envelope.checksum`) |

New groups: `headers`, `envelope`, `domain`, `event_store`, `extensions`.

### 7. Add `@apply` handlers for every event-sourced event

For `is_event_sourced=True` aggregates, `@apply` handlers are now mandatory and run in both the live path and during replay. Business methods must no longer mutate state directly, only raise events.

```
# fragment
# Before: direct mutation in business methods
@domain.aggregate(is_event_sourced=True)
class Account:
    balance = Float()

    def withdraw(self, amount):
        self.balance -= amount                 # Direct mutation
        self.raise_(Withdrawn(amount=amount))

    @apply
    def on_withdrawn(self, event):
        self.balance -= event.amount           # Only ran during replay
```

After, `@apply` handles all state mutation. Replay starts from a blank aggregate, so the first event's handler sets the identity and the opening balance:

```
@domain.event(part_of="Account")
class AccountOpened:
    account_id = Identifier(required=True)
    balance = Float(required=True)


@domain.event(part_of="Account")
class Withdrawn:
    amount = Float(required=True)


@domain.aggregate(event_sourced=True)
class Account:
    balance: Float(default=0.0)

    @classmethod
    def open(cls, balance):
        account = cls._create_new()
        account.raise_(AccountOpened(account_id=account.id, balance=balance))
        return account

    def withdraw(self, amount):
        self.raise_(Withdrawn(amount=amount))  # Only raise the event

    @apply
    def on_opened(self, event: AccountOpened):
        self.id = event.account_id
        self.balance = event.balance

    @apply
    def on_withdrawn(self, event: Withdrawn):
        self.balance -= event.amount  # Runs in live path AND replay
```

A missing `@apply` handler now raises `IncorrectUsageError`, both in `raise_()` and during replay. In 0.14 the same case raised `NotImplementedError` in place of `IncorrectUsageError`, and only during replay. Code that catches `NotImplementedError` for this case must catch `IncorrectUsageError` instead.

### 8. Handle `from __future__ import annotations`

Annotation-style field definitions do not work with PEP 563 deferred evaluation. If you use `from __future__ import annotations`, either:

- Remove the import if not needed, or
- Use assignment style: `name = String(max_length=50)`
- Use raw Pydantic style: `name: Annotated[str, Field(max_length=50)]`

______________________________________________________________________

## Behavioral changes

These won't necessarily break your code, but may change runtime behavior.

### Invariants skip when field validation fails

Pre- and post-invariants now only run if field-level validation passes. If your tests expected both field errors and invariant errors together, you will now see only the field errors. Fix those first, invariants evaluate after.

### HasMany `add_*`/`remove_*` trigger pre-invariants

`add_<field>()` and `remove_<field>()` now evaluate `@invariant.pre` checks, matching the behavior of direct assignment. You may see new invariant errors where these methods previously bypassed checks.

### `to_dict()` vs `model_dump()`

`to_dict()` is the canonical serialization method for domain elements. Avoid using Pydantic's `model_dump()` directly. It does not handle domain-specific concerns correctly:

| Aspect             | `to_dict()`                 | `model_dump()`       |
| ------------------ | --------------------------- | -------------------- |
| Reference fields   | Skipped                     | May be included      |
| ValueObject fields | Nested dict at domain level | Flat Pydantic output |
| DateTime values    | Strings                     | `datetime` objects   |

Always use `to_dict()` for serializing domain elements.

### IDE setup

Annotation-style fields may confuse type checkers. **Pyright/Pylance:** set `"reportInvalidTypeForm": false` in `pyrightconfig.json`. **mypy:** enable the plugin with `plugins = ["protean.ext.mypy_plugin"]` in `pyproject.toml`.

### Elasticsearch: explicit field mappings and re-indexing

The Elasticsearch adapter now builds **explicit index mappings** from aggregate/entity attributes instead of relying on Elasticsearch's dynamic mapping. String fields are mapped as `Keyword` (exact match) by default.

**Re-index required.** Existing Elasticsearch indexes created with prior versions use dynamic mappings where string fields are `text` with an auto-generated `.keyword` subfield. After upgrading, queries target the field name directly (without `.keyword`), so old indexes will return incorrect results. Drop and recreate your Elasticsearch indexes after upgrading:

```
def recreate_indexes():
    with domain.domain_context():
        domain.drop_database()
        domain.setup_database()
```

`domain.drop_database()` drops the tables and indexes of every managed database, and the event store's tables when the event store manages them. It deletes the data in each of them. Back up the data you need from the other databases before you run it.

Or use the CLI: `protean db drop && protean db setup`.

**Custom models for full-text search.** If you need full-text search with analyzers on specific fields, define a custom `@domain.database_model` using `elasticsearch.dsl` field types directly:

```
@domain.aggregate(database="elasticsearch")
class Article:
    title = String(required=True)
    category = String()


from elasticsearch import dsl


@domain.database_model(part_of=Article)
class ArticleModel:
    # Text field with analyzer for full-text search
    title = dsl.Text(analyzer="standard", fields={"keyword": dsl.Keyword()})
    # Fields not listed here are auto-mapped from the aggregate
```

User-defined fields take precedence; unmapped attributes are filled in automatically.

______________________________________________________________________

## Upgrade checklist

1. Update dependencies: `uv add protean@"^0.15.0"`
1. Search for `List` used for VO embedding, wrap the VO class in a `ValueObject` descriptor: `List(content_type=ValueObject(...))`
1. Search for VO constructors with extra kwargs, remove them
1. Search for `domain.publish()`, replace with `domain.brokers["default"].publish()`
1. Search for `Message.from_dict`, `.to_object`, `.to_message`, rename and update imports to `protean.utils.eventing`
1. Search for `MessageRecord`, replace with `Message`
1. Search for flat metadata access (`msg._metadata.id`, etc.), update to hierarchical structure
1. For ES aggregates, add `@apply` handlers, remove direct state mutation from business methods
1. If using `from __future__ import annotations`, switch to assignment-style fields
1. If using Elasticsearch, drop and recreate indexes (mapping format changed)
1. Run your test suite, fix any new validation or invariant errors

______________________________________________________________________

## What's new

Protean 0.15 adds significant new capabilities. For full details, see the documentation for each topic.

**CQRS read side**, `@domain.query`, `@domain.query_handler`, `domain.dispatch()`, `domain.view_for()`, `domain.connection_for()`, and `ResultSet` pagination (`page`, `total_pages`, `has_next`).

**Process managers**, `@domain.process_manager` for stateful, multi-aggregate process coordination with event store persistence.

**Event sourcing**, `@domain.upcaster` for schema evolution, temporal queries (`repo.get(id, at_version=N)` / `as_of=datetime`), manual snapshots (`domain.create_snapshot()`), and the `protean.testing.given` BDD-style test DSL.

**Observability**, `protean observatory` monitoring dashboard with Prometheus metrics, SSE streaming, and subscription lag tracking. `structlog` integration and FastAPI `DomainContext` middleware.

**Message tracing**, End-to-end `correlation_id` and `causation_id` propagation via `domain.process(cmd, correlation_id="...")`. Causation chain API and `@domain.command_enricher` hooks.

**Reliability**, Dead letter queue with replay, projection rebuilding (`domain.rebuild_projection()` and `protean projection rebuild` CLI), priority lanes for two-lane event routing, and Redis-backed command idempotency (`domain.process(cmd, idempotency_key="...")`).

**Scaling**, Multi-worker supervisor via `protean server --workers N`.

**Infrastructure**, Database lifecycle API (`domain.setup_database()`, `domain.truncate_database()`, `domain.drop_database()`) and `protean db` CLI commands. `DomainFixture` pytest plugin. Provider registry via entry points. Adapter conformance testing. Event store inspection CLI (`protean events`). Python 3.11–3.14 support.
