---
table: fields
order: 30
---
**A field with `choices` reads text as the field without them does**

The text of a choice, such as `"2.0"` for `Decimal("2.00")`, is accepted, and the field holds the choice.
In 0.18, a `time`, `date`, `timedelta`, `Decimal`, `int`, `float`, `bool` or `IntEnum` field raised `ValidationError` for it.
The change also covers list items, set items and dict values.
A `timedelta` field still refuses [text with a negative day count and a time](#a-timedelta-field-refuses-text-with-a-negative-day-count-and-a-time).

---fix---

Change each test or caller that expects `ValidationError` for the text of a choice.
To refuse text, check the type before you pass the value.
[`choices`](../../reference/fields/arguments.md#choices) lists the fields that still refuse text.
