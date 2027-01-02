---
table: server
---
**An unknown subscription profile raises at `init()`**

`init()` raises `ConfigurationError` when a handler takes an unknown profile from its own options, from its section under `[server.subscriptions]` or from `default_subscription_profile`.
In a domain with a handler, it also raises when `[server.subscriptions]` or a handler's section in it is not a table, and when `[server.profiles]` is invalid, such as a custom profile with an unknown field.
A section that matches no handler passes.
In 0.18 `init()` passed, and the server failed at startup when a subscription used the invalid setting.

---fix---

Correct the setting that the error names.
For an unknown profile, the error lists the valid profiles.
