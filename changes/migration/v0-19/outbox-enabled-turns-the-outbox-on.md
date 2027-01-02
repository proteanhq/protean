---
table: server
---
**`[outbox] enabled` turns the outbox on**

`enabled` under `[outbox]` turns the outbox on or off.
`enable_outbox = true` and `default_subscription_type = "stream"` still turn it on while `enabled` is unset.
Each emits `RemovedInProtean021Warning`, and 0.21.0 removes both switches.

---fix---

Set `enabled = true` under `[outbox]`.
Delete `enable_outbox`.
Keep `default_subscription_type`, which still selects the subscription type.
