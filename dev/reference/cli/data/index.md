# Data Commands

Commands for managing databases, event stores, and data inspection.

- [`protean db`](https://docs.proteanhq.com/dev/reference/cli/data/database/index.md): Database setup, teardown, and migrations
- [`protean events`](https://docs.proteanhq.com/dev/reference/cli/data/events/index.md): Inspect event store contents
- [`protean eventstore`](https://docs.proteanhq.com/dev/reference/cli/data/eventstore/index.md): Check event-store integrity, and print the table DDL of the `sql` event store and prune its events
- [`protean eventstore dlq`](https://docs.proteanhq.com/dev/reference/cli/data/eventstore-dlq/index.md): Inspect exhausted event-store positions
- [`protean snapshot`](https://docs.proteanhq.com/dev/reference/cli/data/snapshot/index.md): Create aggregate snapshots
- [`protean projection`](https://docs.proteanhq.com/dev/reference/cli/data/projection/index.md): Rebuild projections and check their status
- [`protean outbox`](https://docs.proteanhq.com/dev/reference/cli/data/outbox/index.md): Reconcile the outbox with the event store, and release partition keys that an abandoned row halts
- [`protean idempotency`](https://docs.proteanhq.com/dev/reference/cli/data/idempotency/index.md): Prune consume-side idempotency markers
