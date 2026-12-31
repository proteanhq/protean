---
table: server
order: 40
---
**Outbox reconcile rejects an unknown provider**

When the domain has an outbox, `reconcile_outbox()` raises `ConfigurationError` for a provider with no outbox.
`protean outbox reconcile --provider` prints the message on stderr and exits 2.

---fix---

Correct the provider name, or catch `ConfigurationError` where the provider may have no outbox.
See [`protean outbox reconcile`](../../reference/cli/data/outbox.md#protean-outbox-reconcile).
