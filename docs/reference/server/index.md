# Server Reference

Configuration and operational reference for Protean's async processing server.

For a conceptual overview, see
[Async Processing](../../concepts/async-processing/index.md).
For running the server, see [Running the Server](../../guides/server/index.md).

- [**Subscription Types**](./subscription-types.md): How StreamSubscription and EventStoreSubscription read messages, their options, and when to use each.
- [**Sequential by Partition Key**](./sequential-by.md): The `sequential_by` option, which processes events that share a partition key one at a time and in order.
- [**Configuration**](./configuration.md): Subscription configuration: the priority hierarchy, built-in and custom profiles, the options reference, and how to set options on a handler, in `domain.toml` and per environment.
- [**Supervisor**](./supervisor.md): Multi-worker deployment with the supervisor process.
- [**Observability**](./observability.md): Observatory dashboard, traces, and Prometheus metrics.
- [**Hardening**](./hardening.md): Connection pools, health probes, DLQ policy, subscription profiles, OpenTelemetry metrics, shutdown, optimistic locking, hot reload.
