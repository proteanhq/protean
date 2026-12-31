---
table: fields
order: 40
---
**A `timedelta` field refuses text with a negative day count and a time**

A `timedelta` field raises `ValidationError` for text such as `"-1 day, 1:00:00"`, alone and as a list item, a set item or a dict value.
An `update_all()` that sets the field raises it too.
In 0.18, the field held 25 hours back for that text, and Python's `str()` writes the same text for 23 hours back.
A default that is such text raises `IncorrectUsageError`, unless the field has a `before`, `wrap` or `plain` Pydantic validator.

---fix---

Pass a `timedelta`, or its ISO 8601 text, such as `"-PT23H"`.
When you kept such text in a `str` field of an aggregate or an event, find the program that wrote it.
Replace `"-1 day, 1:00:00"` with `"-PT23H"` when Python's `str()` wrote it, and with `"-P1DT1H"` when the writer meant 25 hours back.
[Text for a `timedelta` field](../../reference/fields/simple-fields.md#text-for-a-timedelta-field) lists the fields that skip the rule.
