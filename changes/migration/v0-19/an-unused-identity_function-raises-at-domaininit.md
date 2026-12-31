---
table: domain-model
order: 100
---
**An unused `identity_function` raises at `domain.init()`**

A domain with an `identity_function` and the default `identity_strategy`, `uuid`, makes `domain.init()` raise `ConfigurationError`, unless a field declared in the 0.18 form uses the function.
`protean check` reports the same error.

---fix---

Remove `identity_function` from `Domain(...)` to keep UUIDs.
To use the function, set `identity_strategy = "function"` in `domain.toml`.
On the `string` identity type, then declare `id: str = field(identifier=True, max_length=N, default_factory=...)` on each element that relies on the added `id`, as in [A key `str` field needs a `max_length`](#a-key-str-field-needs-a-max_length).
The [`identity_function` reference](../../reference/domain-elements/domain-constructor.md#identity_function) names the elements that raise.
