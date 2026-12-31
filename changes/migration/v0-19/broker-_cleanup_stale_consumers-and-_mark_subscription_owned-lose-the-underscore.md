---
table: adapter-authors
order: 330
---
**Broker `_cleanup_stale_consumers()` and `_mark_subscription_owned()` lose the underscore**

The framework no longer calls `_cleanup_stale_consumers()` or `_mark_subscription_owned()`, so an adapter override of either one stops running.

---fix---

Rename the overrides to `remove_stale_consumers(stream, consumer_group, current_consumer)` and `mark_subscription_owned(stream, consumer_group)`.
