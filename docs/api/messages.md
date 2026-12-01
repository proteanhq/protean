# Messages

Commands, events and queries are the message types in Protean. Commands and
events are immutable DTOs that carry data and tracing metadata.
A query is a read intent that a query handler answers from a projection.

**Guides:**
[Commands](../guides/change-state/commands.md) ·
[Events](../guides/domain-definition/events.md) ·
[Raising Events](../guides/domain-behavior/raising-events.md) ·
[Queries](../guides/consume-state/query-handlers.md)

---

::: protean.core.command.BaseCommand
    options:
      inherited_members: false

---

::: protean.core.event.BaseEvent
    options:
      inherited_members: false

---

::: protean.core.query.BaseQuery
    options:
      inherited_members: false
