# Data Commands

Commands for managing databases, event stores, and data inspection.

- [`protean db`](./database.md): Database setup, teardown, and migrations
- [`protean events`](./events.md): Inspect event store contents
- [`protean eventstore`](./eventstore.md): Check event-store integrity, and print the table DDL of the `sql` event store and prune its events
- [`protean eventstore dlq`](./eventstore-dlq.md): Inspect exhausted event-store positions
- [`protean snapshot`](./snapshot.md): Create aggregate snapshots
- [`protean projection`](./projection.md): Rebuild projections and check their status
- [`protean outbox`](./outbox.md): Reconcile the outbox with the event store, and release partition keys that an abandoned row halts
- [`protean idempotency`](./idempotency.md): Prune consume-side idempotency markers
