---
table: persistence
order: 60
---
**A standard repository on an event-sourced aggregate raises**

Registering a standard repository for an event-sourced aggregate raises `IncorrectUsageError` with code `USAGE_REPOSITORY_ON_EVENT_SOURCED_AGGREGATE`.
It raises at registration when the aggregate is already event sourced, and at `domain.init()` otherwise.

---fix---

Declare the repository as a subclass of `EventSourcedRepository` with the aggregate as `part_of`.
`domain.repository_for()` then returns an instance of it.
