# CQRS

CQRS uses different models for command (write) and query (read) actions, so
reading and writing data can be optimized and scaled separately.

[What Elements Do I Need?](../../guides/pathways/index.md#what-elements-do-i-need)
shows which elements CQRS uses.

## Workflow

![CQRS](../../images/cqrs-workflow.jpg)

The CQRS pathway describes the write side under
[Request Flow](../../guides/pathways/cqrs.md#request-flow).

A [query handler](../building-blocks/query-handlers.md) answers read requests
from a projection.
