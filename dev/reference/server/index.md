# Server Reference

Configuration and operational reference for Protean's async processing server.

For a conceptual overview, see [Async Processing](https://docs.proteanhq.com/dev/concepts/async-processing/index.md). For running the server, see [Running the Server](https://docs.proteanhq.com/dev/guides/server/index.md).

- [**Subscription Types**](https://docs.proteanhq.com/dev/reference/server/subscription-types/index.md): How StreamSubscription and EventStoreSubscription read messages, their options, and when to use each.
- [**Sequential by Partition Key**](https://docs.proteanhq.com/dev/reference/server/sequential-by/index.md): The `sequential_by` option, which processes events that share a partition key one at a time and in order.
- [**Configuration**](https://docs.proteanhq.com/dev/reference/server/configuration/index.md): Subscription configuration: the priority hierarchy, built-in and custom profiles, the options reference, and how to set options on a handler, in `domain.toml` and per environment.
- [**Supervisor**](https://docs.proteanhq.com/dev/reference/server/supervisor/index.md): Multi-worker deployment with the supervisor process.
- [**Observability**](https://docs.proteanhq.com/dev/reference/server/observability/index.md): Observatory dashboard, traces, and Prometheus metrics.
- [**Hardening**](https://docs.proteanhq.com/dev/reference/server/hardening/index.md): Connection pools, health probes, DLQ policy, subscription profiles, OpenTelemetry metrics, shutdown, optimistic locking, hot reload.
