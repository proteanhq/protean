# Handlers

Command handlers, event handlers, and query handlers process messages. Command
and event handlers are associated with aggregates and use the `@handle`
decorator. Query handlers are associated with projections and use the `@read`
decorator.

**Guides:**
[Command Handlers](../../guides/change-state/command-handlers.md) ·
[Event Handlers](../../guides/consume-state/event-handlers.md) ·
[Query Handlers](../../guides/consume-state/query-handlers.md)

---

::: protean.CommandHandler
    options:
      inherited_members: false

---

::: protean.EventHandler
    options:
      inherited_members: false

---

::: protean.QueryHandler
    options:
      inherited_members: false

---

## Decorators

::: protean.handle
    options:
      heading_level: 3
      members: false

::: protean.read
    options:
      heading_level: 3
      members: false
