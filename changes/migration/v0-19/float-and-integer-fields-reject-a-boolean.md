---
section: true
order: 390
checklist: migrate-data
---
## A `float` or `int` field rejects a boolean {#float-and-integer-fields-reject-a-boolean}

A `float` or `int` field accepted `True` and `False` and stored them as
`1.0` and `0.0`, or `1` and `0`. A `list[float]` or `list[int]` field did the same
for each element. A flag passed to a numeric field by mistake was saved as a
number with no error.

The fields now reject `True` and `False` with a `ValidationError` keyed on the
field name. This holds at construction on aggregates, entities, value objects,
commands and events, and on assignment to an aggregate or entity field. The fields accept every other value
they accepted before, including a string that holds a number. `decimal.Decimal`
and `bool` fields are unchanged.

```python
# fragment
reading = Reading(count=True)
# ValidationError: {'count': ['Input should be a valid number, not a boolean']}
```

When your code means to store a flag as a number, convert it first:

```python
# fragment
reading = Reading(count=int(is_enabled), temperature=float(is_enabled))
```

An event stored before 0.19 with `true` or `false` in a `float` or `int`
field now raises `DeserializationError` when it is read back. Correct the
stored data, or raise the event's version and register an upcaster from the
old version to the new one that converts the value to a number. When you
correct a stored payload in place, also set `metadata.envelope.checksum` to
`MessageEnvelope.compute_checksum(corrected_payload)`, imported from
`protean.utils.eventing`. Protean checks the checksum when it reads the event,
and a payload that no longer matches raises `DeserializationError`. See
[Bump the version and write upcasters](../evolving-events.md#bump-the-version-and-write-upcasters).
