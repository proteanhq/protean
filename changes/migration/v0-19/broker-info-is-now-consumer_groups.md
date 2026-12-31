---
table: server
order: 170
---
**Broker `info()` is now `consumer_groups()`**

`domain.brokers[name].info()` raises `AttributeError` and has no public replacement.
`protean subscriptions status` reports an inline-broker subscriber as `lagging` while a delivered message waits for its acknowledgement.

---fix---

Remove calls to `info()` on the service.
A custom adapter implements `consumer_groups()`, which returns a dict of `ConsumerGroupInfo` keyed by group name.
The [status values](../../reference/cli/runtime/subscriptions.md#status-values) define `lagging`.
