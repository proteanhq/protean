---
table: fields
order: 10
---
**A `bytes` field reads text as base64, and `to_dict()` writes JSON forms**

A `bytes` field reads a `str` as strict standard base64 and raises `ValidationError` on text that is not valid base64.
`to_dict()` and message payloads write `time`, `timedelta` and `bytes` values as text and a `set` as a list.

---fix---

Pass `bytes`, such as `"hello".encode()`, or base64 text to a `bytes` field.
Read `to_dict()` output in the [JSON forms](../../reference/fields/simple-fields.md#json-forms), or pass the dict to the element's [`from_dict` with `rebuild=True`](#a-load-checks-every-stored-value).
