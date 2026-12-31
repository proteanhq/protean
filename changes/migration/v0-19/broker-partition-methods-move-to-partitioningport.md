---
table: server
order: 210
---
**Broker partition methods move to `PartitioningPort`**

`domain.brokers[name]` has no public partition methods.
A broker that declares `STREAM_PARTITIONING` without subclassing `PartitioningPort` raises `ConfigurationError` at `domain.init()`.

---fix---

Check `BrokerCapabilities.STREAM_PARTITIONING in broker.capabilities`, then call `partition_keys` on `broker._adapter`.
A custom broker subclasses `PartitioningPort` and implements the methods of the [partitioning contract](../../reference/adapters/broker/partitioning.md).
