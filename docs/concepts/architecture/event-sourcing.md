# Event Sourcing

Event Sourcing is a pattern where the state of a system is derived by replaying
a sequence of events, allowing complete reconstruction and auditing of past
states.

[What Elements Do I Need?](../../guides/pathways/index.md#what-elements-do-i-need)
shows which elements Event Sourcing uses.

## Workflow

![Event Sourcing](../../images/es-workflow.jpg)

The Event Sourcing pathway describes the write side under
[Request Flow](../../guides/pathways/event-sourcing.md#request-flow).

A [query handler](../building-blocks/query-handlers.md) answers read requests
from a projection.
