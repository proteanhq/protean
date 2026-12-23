# Event Sourcing

Event Sourcing is a pattern where the state of a system is derived by replaying a sequence of events, allowing complete reconstruction and auditing of past states.

[What Elements Do I Need?](https://docs.proteanhq.com/dev/guides/pathways/#what-elements-do-i-need) shows which elements Event Sourcing uses.

## Workflow

The Event Sourcing pathway describes the write side under [Request Flow](https://docs.proteanhq.com/dev/guides/pathways/event-sourcing/#request-flow).

A [query handler](https://docs.proteanhq.com/dev/concepts/building-blocks/query-handlers/index.md) answers read requests from a projection.
