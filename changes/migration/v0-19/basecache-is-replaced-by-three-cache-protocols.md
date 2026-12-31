---
table: adapter-authors
order: 130
---
**`BaseCache` is replaced by three cache protocols**

Importing `BaseCache` from `protean.port.cache` raises `ImportError`.
`Domain.init()` raises `ConfigurationError` for an adapter that declares `TTL` or `PATTERN_MATCH` without the matching protocol, or that lacks `capabilities` or `config`.
On a cache whose adapter does not declare `TTL`, `add()` with an explicit TTL raises `NotSupportedError`, and `add()` without a TTL stores an entry with no expiry.
`set_ttl`, `get_ttl`, `count`, `remove_by_key_pattern` and `_get_all` raise `NotSupportedError` on a cache whose adapter does not declare the capability they need.

---fix---

Rewrite the adapter on `CachePort`, adding `CacheTTLPort` for `TTL` and `CachePatternPort` for `PATTERN_MATCH`.
The adapter stores plain dicts under string keys.
Call `add()` with a TTL, `set_ttl`, `get_ttl`, `count`, `remove_by_key_pattern` and `_get_all` only on a cache whose adapter declares the capability they need.
