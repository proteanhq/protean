---
table: server
order: 200
---
**Broker `read_blocking()` and `read_blocking_streams()` take `limit`**

Passing `count=` to `read_blocking()` or `read_blocking_streams()` fails.
A broker that declares `BLOCKING_READ` without subclassing `BlockingReadPort` raises `ConfigurationError` at `domain.init()`.

---fix---

Rename `count` to `limit`.
A custom broker that declares `BLOCKING_READ` or `ENTERPRISE_STREAMING` subclasses `BlockingReadPort` and implements `read_blocking` and `read_blocking_streams`.
See [Capability Ports](../../reference/adapters/broker/index.md#capability-ports).
