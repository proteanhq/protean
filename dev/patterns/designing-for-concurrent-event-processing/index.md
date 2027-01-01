# Designing for Concurrent Event Processing

## The Problem

A developer builds a HubSpot integration with two event handlers. One handles Client Creation (CC) webhooks, the other handles Client-Contact Association Changes (CCA). When a user creates a client in HubSpot, both webhooks fire in rapid succession:

```
# fragment
class ClientCreationHandler(EventHandler, part_of=Client):
    @handle(HubspotClientCreated)
    def on_created(self, event: HubspotClientCreated):
        repo = current_domain.repository_for(Client)
        client = Client(hubspot_id=event.hubspot_id, name=event.name)
        repo.add(client)


class ClientAssociationHandler(EventHandler, part_of=Client):
    @handle(HubspotAssociationChanged)
    def on_association_changed(self, event: HubspotAssociationChanged):
        repo = current_domain.repository_for(Client)
        try:
            client = repo.get_by_hubspot_id(event.hubspot_id)
        except ObjectNotFoundError:
            # Client doesn't exist yet -- create it
            client = Client(hubspot_id=event.hubspot_id)
        client.update_contacts(event.contacts)
        repo.add(client)
```

In production, two workers pick up these events concurrently. The CC handler begins creating the Client aggregate. Simultaneously, the CCA handler looks for the Client, doesn't find it yet (CC hasn't committed), and creates its own copy. Result: duplicate Client records.

This bug is invisible in single-worker testing, code review, and local development. It only manifests under production concurrency.

The "find or create" pattern in the CCA handler *looks* reasonable. But it is fundamentally unsafe in a concurrent environment because it assumes that reads and writes from different handlers are serialized. They are not.

______________________________________________________________________

## The Four Concurrency Problem Classes

The HubSpot incident is one instance of a broader class of concurrency issues in event-driven systems. Understanding the taxonomy helps you pick the right solution.

### Class 1: Concurrent entity creation

Multiple events trigger creation logic for the same aggregate. Without coordination, duplicates are created.

**Example:** Two webhooks both try to create the same Client. The first handler's write hasn't committed when the second handler checks for existence.

### Class 2: Concurrent aggregate mutation

Multiple events modify the same aggregate instance simultaneously. Without version checking, the last write silently overwrites the first, losing state changes.

**Example:** Two handlers update the same Order's status concurrently. One sets it to "paid", the other to "shipped". The last writer wins, and one status change is lost.

### Class 3: Causal dependency violation

Event B depends on the side effects of event A (e.g., B reads an entity that A creates). When processed concurrently, B may execute before A's effects are visible.

**Example:** An `AssociationChanged` event expects a Client from a `ClientCreated` event. That `ClientCreated` event hasn't been committed yet.

### Class 4: Duplicate processing

The same event is delivered to the same handler twice (at-least-once delivery). Without idempotency, the handler's side effects are applied twice.

**Example:** A server crash between event processing and subscription position update causes the event to be redelivered on restart.

______________________________________________________________________

## The Pattern

Map each concurrency problem class to the Protean mechanism that addresses it. Don't invent new infrastructure, compose the existing building blocks.

| Problem Class        | Primary Solution                  | Protean Mechanism                                |
| -------------------- | --------------------------------- | ------------------------------------------------ |
| Concurrent creation  | Process Manager or single handler | `ProcessManager` base with `correlate`           |
| Concurrent mutation  | Optimistic concurrency control    | Automatic `_version` + `@handle` retry           |
| Causal dependency    | Process Manager                   | PM tracks state, buffers until prerequisites met |
| Duplicate processing | Idempotent operations             | Set-based design, dedup tracking                 |

The key insight: **most concurrency bugs in event-driven systems are structural problems, not infrastructure problems.** They arise from handler topology (which handlers process which events) rather than from missing framework features. Restructuring how handlers are organized eliminates the race conditions entirely.

______________________________________________________________________

## How Protean Already Protects You

### Optimistic Concurrency Control (always-on)

Every aggregate has an automatic `_version` field. The DAO checks this version on every save and raises `ExpectedVersionError` if another transaction modified the aggregate since it was loaded. The `@handle` decorator automatically retries on version conflicts with exponential backoff:

```
# domain.toml — these are the defaults
[server.version_retry]
enabled = true
max_retries = 3
base_delay_seconds = 0.05
max_delay_seconds = 1.0
```

This means **Class 2 (concurrent mutation) is already handled.** If two handlers modify the same aggregate concurrently, one succeeds and the other retries with fresh state. You don't need to opt into this. It is the default behavior.

For more on classifying version conflicts by business meaning, see [Optimistic Concurrency as Design Tool](https://docs.proteanhq.com/dev/patterns/optimistic-concurrency-as-design-tool/index.md).

### Process Managers (for coordination)

Some events have causal dependencies: one event must be processed before another can safely execute. For these events, a [Process Manager](https://docs.proteanhq.com/dev/patterns/coordinating-long-running-processes/index.md) is the DDD-correct solution. The Process Manager correlates related events, tracks what has happened, and issues commands in the right order.

### Idempotent handler patterns (for duplicates)

Protean's at-least-once delivery means every event handler must be safe to run more than once. The [Idempotent Event Handlers](https://docs.proteanhq.com/dev/patterns/idempotent-event-handlers/index.md) pattern covers three strategies: naturally idempotent operations, deduplication, and upserts.

### Command idempotency (at the submission boundary)

For commands submitted by external callers, Protean provides a Redis-backed `IdempotencyStore` that prevents duplicate processing. See [Command Idempotency](https://docs.proteanhq.com/dev/patterns/command-idempotency/index.md).

______________________________________________________________________

## Applying the Pattern

The HubSpot bug can be fixed in three ways. Choose based on the complexity of your integration. Solutions A and B use the `Client` aggregate, its repository and the two webhook events shown with Solution A.

### Solution A: Combine into a single handler

The simplest fix. If both events target the same aggregate, a single handler serializes processing naturally. Within one handler's subscription, events are processed sequentially.

```
class Client(Aggregate):
    hubspot_id: str = field(max_length=255, unique=True)
    name: str | None = field(max_length=200, default=None)
    contacts: list[str] = field(default_factory=list)

    def update_contacts(self, contacts: list[str]) -> None:
        self.contacts = contacts


class ClientRepository(Repository, part_of=Client):
    def get_by_hubspot_id(self, hubspot_id: str) -> Client:
        return self.find_by(hubspot_id=hubspot_id)


class HubspotClientCreated(Event, part_of=Client):
    hubspot_id: str
    name: str


class HubspotAssociationChanged(Event, part_of=Client):
    hubspot_id: str
    contacts: list[str] = field(default_factory=list)


from typing import cast


class HubspotClientHandler(EventHandler, part_of=Client):
    @handle(HubspotClientCreated)
    def on_created(self, event: HubspotClientCreated):
        repo = current_domain.repository_for(Client)
        client = Client(hubspot_id=event.hubspot_id, name=event.name)
        repo.add(client)

    @handle(HubspotAssociationChanged)
    def on_association_changed(self, event: HubspotAssociationChanged):
        repo = cast(ClientRepository, current_domain.repository_for(Client))
        client = repo.get_by_hubspot_id(event.hubspot_id)
        # No "find or create": the Client was created by on_created,
        # which ran first because events are ordered within a handler
        client.update_contacts(event.contacts)
        repo.add(client)
```

This works because a single handler subscription processes events from the same stream sequentially, in the order they were written. When `HubspotClientCreated` is written first, it is always processed before `HubspotAssociationChanged`. If the association event is written first, `get_by_hubspot_id` raises `ObjectNotFoundError`. When the source can deliver the two events in either order, use a Process Manager (Solution B).

The `hubspot_id` field is unique, so a redelivered `HubspotClientCreated` fails with a `ValidationError` and writes no second `Client`. To skip the redelivered event, use the handler in [Solution C](#solution-c-idempotent-retry-with-unique-constraints).

**When to use:** Both events target the same aggregate. The handling logic is simple. No cross-aggregate coordination needed.

### Solution B: Process Manager

When the integration involves multiple aggregates or complex state tracking, a Process Manager provides explicit coordination:

```
from typing import cast


class CreateClient(Command, part_of=Client):
    hubspot_id: str
    name: str


class UpdateClientContacts(Command, part_of=Client):
    hubspot_id: str
    contacts: list[str] = field(default_factory=list)


class ClientCommandHandler(CommandHandler, part_of=Client):
    @handle(CreateClient)
    def create(self, command: CreateClient):
        current_domain.repository_for(Client).add(
            Client(hubspot_id=command.hubspot_id, name=command.name)
        )

    @handle(UpdateClientContacts)
    def update_contacts(self, command: UpdateClientContacts):
        repo = cast(ClientRepository, current_domain.repository_for(Client))
        client = repo.get_by_hubspot_id(command.hubspot_id)
        client.update_contacts(command.contacts)
        repo.add(client)


class HubspotClientOnboarding(ProcessManager, stream_categories=["hubspot::client"]):
    hubspot_id: str = field(identifier=True)
    client_created: bool = False
    pending_contacts: list[str] = field(default_factory=list)

    @handle(HubspotClientCreated, start=True, correlate="hubspot_id")
    def on_created(self, event: HubspotClientCreated):
        if self.client_created:
            # A repeated delivery of the creation event
            return

        self.client_created = True
        self.hubspot_id = event.hubspot_id
        current_domain.process(
            CreateClient(hubspot_id=event.hubspot_id, name=event.name)
        )

        # Process any contacts that arrived before the client was created
        if self.pending_contacts:
            current_domain.process(
                UpdateClientContacts(
                    hubspot_id=self.hubspot_id,
                    contacts=self.pending_contacts,
                )
            )
            self.pending_contacts = []

    # start=True as well: the association event can be the first one to
    # arrive, and a process manager skips a non-start event it has no
    # instance for.
    @handle(HubspotAssociationChanged, start=True, correlate="hubspot_id")
    def on_association_changed(self, event: HubspotAssociationChanged):
        if not self.client_created:
            # Buffer: the client has not been created yet
            self.hubspot_id = event.hubspot_id
            self.pending_contacts = event.contacts
            return

        current_domain.process(
            UpdateClientContacts(
                hubspot_id=event.hubspot_id,
                contacts=event.contacts,
            )
        )
```

The Process Manager accepts the two events in either order. If the association event arrives before the creation event, the contacts are buffered and applied once the client exists. Both handlers are marked `start=True` for this reason: a process manager skips an event when no instance exists for its correlation value and the handler is not a start handler.

A redelivered `CreateClient` command fails on the unique `hubspot_id` key with a `ValidationError` and writes no second `Client`. To skip the redelivered command, check for the key first, as the handler in [Solution C](#solution-c-idempotent-retry-with-unique-constraints) does.

**When to use:** Events have causal dependencies. Multiple aggregates are involved. You need explicit state tracking of the integration flow.

### Solution C: Idempotent retry with unique constraints

If the aggregate has a unique business key, the database prevents duplicates, and the handler skips work that an earlier delivery already did:

```
class Client(Aggregate):
    hubspot_id: str = field(max_length=255, unique=True)
    name: str | None = field(max_length=200, default=None)
    contacts: list[str] = field(default_factory=list)

    def update_contacts(self, contacts: list[str]) -> None:
        self.contacts = contacts  # Set-based, naturally idempotent


class ClientRepository(Repository, part_of=Client):
    def get_by_hubspot_id(self, hubspot_id: str) -> Client:
        return self.find_by(hubspot_id=hubspot_id)

    def exists_for(self, hubspot_id: str) -> bool:
        return self.query.filter(hubspot_id=hubspot_id).count() > 0


from typing import cast


class HubspotClientHandler(EventHandler, part_of=Client):
    @handle(HubspotClientCreated)
    def on_created(self, event: HubspotClientCreated):
        repo = cast(ClientRepository, current_domain.repository_for(Client))
        if repo.exists_for(event.hubspot_id):
            return  # An earlier delivery already created this Client

        # Two runs can both pass the check above. The unique constraint
        # makes the second write fail (a ValidationError at add, or a
        # TransactionError at commit), so no duplicate is written and
        # that run's transaction rolls back.
        repo.add(Client(hubspot_id=event.hubspot_id, name=event.name))

    @handle(HubspotAssociationChanged)
    def on_association_changed(self, event: HubspotAssociationChanged):
        repo = cast(ClientRepository, current_domain.repository_for(Client))
        client = repo.get_by_hubspot_id(event.hubspot_id)
        client.update_contacts(event.contacts)
        repo.add(client)
```

The unique constraint on `hubspot_id` prevents duplicates at the database level. A second `Client` with the same `hubspot_id` fails, and its transaction rolls back. How it fails depends on timing. If the first Client is already committed, `repo.add` raises a `ValidationError`. If both runs pass `exists_for` before either commits, the database rejects the second commit, and the unit of work raises a `TransactionError` that wraps the database's integrity error. Neither is an `ExpectedVersionError`, so the `@handle` version retry does not re-run the handler. The retry comes from the subscription instead: it delivers a failed message again, up to its `max_retries` setting. On the next delivery, `exists_for` finds the Client and `on_created` returns without writing. The same redelivery covers an association event that arrives before the Client exists, where `get_by_hubspot_id` raises `ObjectNotFoundError` on the first try.

**When to use:** The aggregate has a natural unique business key. Both handlers are idempotent. The flow is simple enough that explicit coordination is overkill.

______________________________________________________________________

## Decision Tree

When you're unsure which approach to use, follow this sequence:

**Quick rules of thumb:**

1. **Two handlers, same aggregate?** Combine into one handler. This is the simplest and most common fix.
1. **Events must be ordered?** Process Manager. It tracks what has happened and what to do next.
1. **Same aggregate modified from different streams?** OCC already protects you. Classify the conflict by business meaning.
1. **External system delivers duplicates?** Make the handler idempotent using set-based operations or dedup tracking.

______________________________________________________________________

## Anti-Patterns

### "Find or create" without coordination

```
# fragment
# UNSAFE: Race condition between find and create
client = repo.find_by_hubspot_id(hubspot_id)
if not client:
    client = Client(hubspot_id=hubspot_id)
    repo.add(client)
```

Between the `find` (returns nothing) and the `add` (creates the entity), another handler can execute the same sequence. Both handlers see "not found", both create the entity, and you get duplicates.

**Fix:** Use a Process Manager (Solution B), combine handlers (Solution A), or rely on unique constraints with retry (Solution C).

### Suppressing `ExpectedVersionError`

```
# fragment
# WRONG: Silencing the version conflict
try:
    repo.add(aggregate)
except ExpectedVersionError:
    pass  # "It's fine, another handler already did it"
```

An `ExpectedVersionError` is not a harmless error that you can ignore. It tells you that another transaction modified the aggregate after the handler loaded it. Silencing it means you are discarding a state change that may have been important. See [Optimistic Concurrency as Design Tool](https://docs.proteanhq.com/dev/patterns/optimistic-concurrency-as-design-tool/index.md) for how to classify these conflicts correctly.

### Assuming single-worker deployment

```
# fragment
# "This can't race because we only run one worker"
```

Single-worker deployment is a scaling decision, not a concurrency guarantee. As soon as you add a second worker, all unprotected handlers become vulnerable. Design for concurrency from the start. On a single worker, designing for concurrency costs nothing, because the patterns are good architecture anyway. When you scale, though, the same design prevents production incidents.

### Splitting causally dependent logic across handlers

When event A creates an entity and event B modifies it, putting them in separate handlers creates a causal dependency that requires explicit coordination. Either combine into one handler or use a Process Manager. Don't rely on event ordering being preserved across handler boundaries.

______________________________________________________________________

## When Not to Use This Pattern

- **Single-handler, single-aggregate operations:** If only one handler modifies an aggregate and events arrive from a single stream, there is no concurrency risk. Protean's subscription model processes events sequentially within a single handler.
- **Read-only projections:** Projectors that build read models from events are naturally idempotent (rebuilding a projection from the same events produces the same result). Concurrency coordination is unnecessary.
- **Fire-and-forget side effects:** Handlers that send emails, call external APIs, or emit notifications don't modify aggregate state. Make them idempotent (don't send the email twice), but they don't need OCC or Process Managers.

______________________________________________________________________

## Summary

| Situation                                 | Solution                  | Pattern Doc                                                                                                                     |
| ----------------------------------------- | ------------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| Two handlers racing on the same aggregate | Combine into one handler  | This page                                                                                                                       |
| Events with causal dependencies           | Process Manager           | [Coordinating Long-Running Processes](https://docs.proteanhq.com/dev/patterns/coordinating-long-running-processes/index.md)     |
| Concurrent aggregate mutation             | OCC (already built-in)    | [Optimistic Concurrency as Design Tool](https://docs.proteanhq.com/dev/patterns/optimistic-concurrency-as-design-tool/index.md) |
| Duplicate event delivery                  | Idempotent handlers       | [Idempotent Event Handlers](https://docs.proteanhq.com/dev/patterns/idempotent-event-handlers/index.md)                         |
| External duplicate commands               | Command idempotency store | [Command Idempotency](https://docs.proteanhq.com/dev/patterns/command-idempotency/index.md)                                     |
| Classifying async failures                | Error classification      | [Classify Async Processing Errors](https://docs.proteanhq.com/dev/patterns/classify-async-processing-errors/index.md)           |

The most common concurrency bug (two handlers racing on the same aggregate) is a structural problem with a structural solution. Before reaching for infrastructure (locks, partitioned streams, framework-level deduplication), look at the handler topology. The simplest fix is usually to combine related handlers or introduce a Process Manager.

The primitives above do not cover one specific case: a single high-throughput handler that must serialize by an entity key without collapsing every key onto one worker. For that case, Protean offers [`sequential_by`](https://docs.proteanhq.com/dev/reference/server/sequential-by/index.md) (per-key sequential processing, [ADR-0028](https://docs.proteanhq.com/dev/adr/0028-partition-per-key-sequential-processing/index.md)). Reach for it only after the structural options above do not fit.
