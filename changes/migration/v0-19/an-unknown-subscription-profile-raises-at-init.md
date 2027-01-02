---
table: server
---
**An unknown subscription profile raises at `init()`**

`init()` raises `ConfigurationError` when a handler or `[server.subscriptions]` names an unknown profile, or when `[server.subscriptions]` is not a table.
In 0.18 `init()` passed, and the server failed at startup.

---fix---

Correct the profile name.
The error lists the valid profiles.
