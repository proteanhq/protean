---
table: adapter-authors
order: 320
---
**Broker `_reclaim_idle_pending()` is now `reclaim_idle_pending()`**

A custom adapter that defines `_reclaim_idle_pending()` no longer matches the `BrokerPort` hook `reclaim_idle_pending()`.

---fix---

Rename the method to `reclaim_idle_pending()` and its `group_name` argument to `consumer_group`.
An adapter without pending-message tracking drops the method, because the Port's default returns an empty dict.
