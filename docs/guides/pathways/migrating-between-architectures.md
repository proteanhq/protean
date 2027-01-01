# Migrating Between Architectures

You can **add commands to a domain that uses application services**, and you
can **event-source an aggregate that stores its current state**, one aggregate
at a time.

Each change keeps the rest of the domain working. Adding commands adds code.
Event-sourcing an aggregate rewrites its methods and its repository.

---

## Add commands to a domain that uses application services

The main change is to send a state change as a command through
`domain.process()`. You also add read-optimized projections.

### Step 1: Extract commands from application service methods

**Before (application service):** Application services receive raw data and orchestrate
directly.

```python
--8<-- "guides/pathways/migrating-between-architectures/001/domain.py:model"
--8<-- "guides/pathways/migrating-between-architectures/001/domain.py:service"
```

**After (command and handler):** Define an explicit command and move the logic to a command
handler.

```python
--8<-- "guides/pathways/migrating-between-architectures/002/domain.py:command-handler"
```

### Step 2: Route through domain.process()

**Before:** Calling the application service directly from your endpoint.

```python
--8<-- "guides/pathways/migrating-between-architectures/001/domain.py:endpoint"
```

**After:** Build a command and hand it to the domain.

```python
--8<-- "guides/pathways/migrating-between-architectures/002/domain.py:endpoint"
```

!!! note
    When the command is handled synchronously (`asynchronous=False`, or
    `command_processing = "sync"` in the domain config), `process()` returns
    the command handler's return value, so an endpoint can return the created
    ID. When the engine handles the command later, the return value does not
    reach the caller. See [Command
    Handlers](../change-state/command-handlers.md) for both modes.

### Step 3: Add events for side effects

Move cross-aggregate coordination from service methods to domain events.
The command handler in Step 1 calls `order.place()`. Raise `OrderPlaced` in
that method:

```python
# fragment
# On the aggregate
class Order(Aggregate):
    # ... fields ...

    def place(self):
        self.status = "placed"
        self.raise_(
            OrderPlaced(
                order_id=self.order_id,
                customer_id=self.customer_id,
                total=self.total,
                item_count=len(self.items),
            )
        )


# React in a separate handler
class InventoryHandler(EventHandler, part_of=Inventory):
    @handle(OrderPlaced)
    def reserve_stock(self, event: OrderPlaced):
        # Update inventory in its own transaction
        ...
```

### Step 4: Add projections for reads

Replace direct aggregate queries with purpose-built projections.

```python
--8<-- "guides/pathways/migrating-between-architectures/002/domain.py:event"
--8<-- "guides/pathways/migrating-between-architectures/002/domain.py:projection"
```

### Migration checklist

- [ ] Identify application service methods that change state
- [ ] Create a command for each state-changing method
- [ ] Create command handlers (one per aggregate)
- [ ] Update endpoints to use `domain.process()`
- [ ] Move cross-aggregate side effects to event handlers
- [ ] Add projections for read-heavy queries
- [ ] Remove application service methods that no endpoint calls any more
- [ ] Run tests at each step to verify behavior is preserved

---

## Event-source an aggregate

The core shift: instead of persisting aggregate state directly, persist the
events that produce that state. The aggregate reconstructs itself by
replaying events.

### Step 1: Mark the aggregate as event-sourced

```python
--8<-- "guides/pathways/migrating-between-architectures/003/domain.py:setup"

--8<-- "guides/pathways/migrating-between-architectures/003/domain.py:before"
```

```python
--8<-- "guides/pathways/migrating-between-architectures/004/domain.py:after"
```

### Step 2: Add @apply methods

Event-sourced aggregates must define `@apply` methods that reconstruct state
from events. These are the **only** place where state changes happen.

```python
--8<-- "guides/pathways/migrating-between-architectures/005/domain.py:event"
--8<-- "guides/pathways/migrating-between-architectures/005/domain.py:aggregate"
```

The pattern is: **command method raises an event, `@apply` method mutates
state**. Because only the `@apply` method changes state, replaying events from
the store produces the same aggregate state.

`place()` is a class method. `_create_new()` gives the new order its identity and
its constant defaults, so the constructor's required-field check does not run before
the event. The `@apply` method then sets every field without a constant default, `id`
included, because replay starts from a blank aggregate.

### Step 3: Update command handlers

Command handlers for event-sourced aggregates use the same pattern: the
repository automatically loads from the event store and saves by appending
events.

```python
--8<-- "guides/pathways/migrating-between-architectures/005/domain.py:command"
--8<-- "guides/pathways/migrating-between-architectures/005/domain.py:handler"
```

### Step 4: Configure the event store

Add event store configuration to your `domain.toml`:

```toml
[event_store]
provider = "message_db"
database_uri = "postgresql://message_store@localhost:5433/message_store"
```

### Step 5: Mix patterns per aggregate

You don't have to migrate everything at once. In one domain, some aggregates
can store their current state while others are event-sourced. Each aggregate
chooses how it stores its state.

```python
--8<-- "guides/pathways/migrating-between-architectures/006/domain.py:mixing"
```

See the
[Architecture Decision](../../concepts/architecture/architecture-decision.md)
guide for criteria on which aggregates benefit from event sourcing.

### Migration checklist

- [ ] Identify aggregates that need audit trails or temporal queries
- [ ] Add `event_sourced=True` to those aggregates
- [ ] Ensure every state mutation goes through `raise_()` + `@apply`
- [ ] Configure the event store in `domain.toml`
- [ ] Verify projections still populate correctly (they consume events, so
      they should work unchanged)
- [ ] Add temporal query tests where needed (`at_version`, `as_of`)
- [ ] Run the full test suite

---

## General advice

**Migrate one aggregate at a time.** Don't try to move your entire domain in
one step. Pick the aggregate that benefits most from the change and migrate
it. The rest can follow later, or stay where they are.

**Keep tests green at every step.** Each transformation above is small enough
to verify independently. Run your tests after each step, not just at the
end.

**The tutorials build complete applications.** If you want to see each
approach in a complete application context:

- [CQRS Tutorial](../../tutorials/bookshelf/index.md): 18 chapters
  building a bookshelf app with commands, command handlers and projections
- [Event Sourcing Tutorial](../../tutorials/fidelis/index.md): 18
  chapters building a banking app with full event sourcing
