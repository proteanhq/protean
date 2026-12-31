---
table: server
order: 60
---
**Idle event-store subscriptions wait up to 1 second between reads**

A new event in an idle category can take up to 1 second longer to reach its handler, and shutdown up to 1 second longer.

---fix---

Set `max_tick_interval = 0` under `[server.event_store_subscription]` to keep the wait at `tick_interval`, as in 0.18.
With the default `tick_interval` of 0, the subscription then reads again at once after an empty read.
[Idle backoff](../../reference/server/subscription-types.md#eventstore-idle-backoff) describes how the wait grows.
