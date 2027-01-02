---
table: server
---
**`[outbox] enabled` turns the outbox on**

`enabled` under `[outbox]` turns the outbox on or off.
`enable_outbox = true` and `default_subscription_type = "stream"` still turn it on while `enabled` is unset.
Each emits `RemovedInProtean021Warning`, and 0.21.0 removes both switches.
While `enabled` is unset, `init()` raises `ConfigurationError` when `enable_outbox` is a string that spells no boolean, such as `"maybe"`.
In 0.18 a domain with a `"stream"` default ignored that string and kept the outbox on.

---fix---

Set `enabled = true` under `[outbox]`.
Delete `enable_outbox`.
Keep `default_subscription_type`, which still selects the subscription type.
