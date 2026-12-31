---
table: fields
order: 310
---
**`Outbox`, `ProcessedMessage` and `MessageHeaders` store times in UTC**

A time given with another offset, such as `+05:30`, reads back as the same instant in UTC.
A time given with no offset reads back as UTC.
Comparing it with a `datetime` that has no offset raises `TypeError`.

---fix---

Compare the instant, and give the other `datetime` an offset.
Code that read the original offset from one of these fields stores the offset in a field of its own.
See [`datetime`](../../reference/fields/simple-fields.md#datetime).
