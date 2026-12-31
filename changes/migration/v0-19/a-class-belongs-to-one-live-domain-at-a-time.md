---
table: domain-model
order: 270
---
**A class belongs to one live domain at a time**

When a second domain registers a class that a live domain holds, `register()` and `init()` raise `IncorrectUsageError`.
`register_external_event()` raises it when its type string differs from the one the holding domain sets.

---fix---

Call `close()` on each domain when its test ends.
Map an event your domain registers only under the domain's own type string.
See [One live domain per class](../compose-a-domain/register-elements.md#one-live-domain-per-class).
