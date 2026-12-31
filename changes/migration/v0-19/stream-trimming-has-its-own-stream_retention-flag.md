---
table: adapter-authors
order: 290
---
**Stream trimming has its own `STREAM_RETENTION` flag**

The `Broker` service skips trimming on a broker without `STREAM_RETENTION`, so an overridden `trim` no longer runs.
A broker that declares the flag without subclassing `StreamRetentionPort` raises `ConfigurationError` at `domain.init()`.

---fix---

Declare `BrokerCapabilities.STREAM_RETENTION`, subclass `StreamRetentionPort` and implement `trim(stream)`.
Remove only entries every consumer group has read and acknowledged, and return the count removed.
