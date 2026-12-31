---
table: fields
order: 160
---
**`dict` fields accept only JSON content**

A free-form dict field, such as one annotated `dict[str, Any]`, raises `ValidationError` at construction and on assignment for [content JSON cannot hold](../../reference/fields/container-fields.md#dict), such as a `datetime`, `Decimal`, set, tuple, enum member, non-finite float or non-`str` key.

---fix---

Convert each value before you assign it, as in `datetime.now().isoformat()`, `str(Decimal("9.99"))` or `Status.OPEN.value`.
Write each key as a `str`.
