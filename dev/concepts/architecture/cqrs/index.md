# CQRS

CQRS uses different models for command (write) and query (read) actions, so reading and writing data can be optimized and scaled separately.

[What Elements Do I Need?](https://docs.proteanhq.com/dev/guides/pathways/#what-elements-do-i-need) shows which elements CQRS uses.

## Workflow

The CQRS pathway describes the write side under [Request Flow](https://docs.proteanhq.com/dev/guides/pathways/cqrs/#request-flow).

A [query handler](https://docs.proteanhq.com/dev/concepts/building-blocks/query-handlers/index.md) answers read requests from a projection.
