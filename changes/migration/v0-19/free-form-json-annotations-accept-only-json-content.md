---
table: fields
order: 170
---
**Free-form JSON annotations accept only JSON content**

A field annotated `dict[str, Any]`, `list[Any]`, `list[dict[str, Any]]` or <code>dict[str, Any] &#124; list[Any]</code>, also on a plain mixin, raises `ValidationError` for content JSON cannot hold.
The rule skips a mixin field that the element takes from a Pydantic model outside Protean.
An enricher that returns such a value makes `raise_()` or `domain.process()` raise.

---fix---

Convert each value before you assign or return it, as the [`dict` row](#dict-fields-accept-only-json-content) shows.
Pass a list in place of a tuple, set or generator inside the value.
Keep `nan` and `inf` out of events when `enable_outbox` is on.
See [the rules for free-form JSON](../../reference/fields/container-fields.md#dict).
