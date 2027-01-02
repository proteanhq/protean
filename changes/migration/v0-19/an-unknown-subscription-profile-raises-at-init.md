---
table: server
---
**An unknown subscription profile raises at `init()`**

`init()` raises `ConfigurationError` when a handler takes an unknown profile from its own options, from its section under `[server.subscriptions]` or from `default_subscription_profile`.
It also raises when `[server.subscriptions]` is not a table.
A section that matches no handler passes.
In 0.18 `init()` passed, and the server failed at startup.

---fix---

Correct the profile name.
The error lists the valid profiles.
