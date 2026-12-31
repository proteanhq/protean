---
table: fields
order: 180
---
**An error inside a `dict` value names its key**

An error inside a `dict` value starts with the value's key in `repr` form, as in `item 'home': `.
An error on a `dict` key names no item.

---fix---

Compare the message with the new text, or match only the text after the `item '<key>': ` start.
