---
section: true
order: 420
checklist: migrate-data
---
## A `str` or collection field refuses an empty value

Before 0.19, a field declared by its annotation accepted an empty value.
`body: str` and `nickname: str = "anon"` accepted `""`, `slots: list[str]`
accepted `[]` and `[""]`, and `nick: str = ""` built.

Protean now applies these rules to a field declared by its annotation:

- A `str` field with no `| None` refuses `""`, with or without a default.
- Each item of a `list[str]` or `set[str]` refuses `""`. The message names the
  item by its index in a list, as in `item 1: ...`, and by its value in a set,
  as in `item '': ...`.
- A `list`, `set` or `dict` field with no default refuses `[]`, `set()` or `{}`.
- A `str` field with no `| None` and the default `""` raises
  `IncorrectUsageError` when Python creates the class.
- A `str` field with no `| None` and no `min_length` that declares
  `max_length=0` or the choice `""` raises `IncorrectUsageError` when Python
  creates the class. A `list`, `set` or `dict` field with no default and no
  `min_length` that declares `max_length=0` raises the same error.
- The IR records `"min_length": 1` on a `str` field with no `| None`, and on a
  `list`, `set` or `dict` field with no default.
- A fact event keeps the `min_length` of each field it copies.
- An annotation on a plain mixin follows the same rules when it has no value, a
  plain default or a `field()`. A plain mixin is a base class that is neither a
  Protean element nor a Pydantic model.
  [Defining fields](../../reference/fields/defining-fields.md) lists the mixin fields the
  rules skip.

A `str | None` field accepts `""`, and so does an item of a
`list[str | None]`.

An error that Pydantic reports on a list or set item now starts with the
item's name. A field validator's error, such as the boolean check on a
`list[int]`, sits on the whole field and names no item. This example shows an item
error:

```python
# fragment
class Calendar(Aggregate):
    slots: list[str]


Calendar(slots=["09:00", 1])
# ValidationError: {'slots': ['item 1: Input should be a valid string']}
```

```python
# fragment
class Note(Aggregate):
    body: str
    slots: list[str]


Note(body="", slots=[])
# ValidationError: {'body': ['String should have at least 1 character'],
#                   'slots': ['List should have at least 1 item after validation, not 0']}

Note(body="Call back", slots=["09:00", ""])
# ValidationError: {'slots': ['item 1: String should have at least 1 character']}


class Member(Aggregate):
    nick: str = ""
# IncorrectUsageError: Field `nick` has the default `""`, and a `str` with no
# `| None` refuses `""`. To allow an empty value, add `min_length=0` to the
# field, as in `nick: str = field(default="", min_length=0)`.
```

### Who is affected

Code that builds an element with `""` in a `str` field, or with an empty
`list`, `set` or `dict` in a collection field that has no default, now gets a
`ValidationError`. A class that declares a `str` field with no `| None` and no
`min_length`, and gives it the default `""`, fails when Python creates it.

Stored data that holds an empty value no longer loads, and this includes a field
that a plain mixin annotates. A repository that reads a row with `""` in such a
`str` field, with `[]` in such a collection field, or with `[""]` in a
`list[str]` field, raises `ValidationError`. A stored event with such a value raises
`DeserializationError` when `to_domain_object()` builds it. So a projection
rebuild or an event-sourced aggregate that replays old events fails on that
event.

Code that compares the text of a list or set item error gets the new
`item <name>: ` start of the message.

An assignment to a process manager field that fails validation raises
Protean's `ValidationError`, as an assignment on an aggregate, entity or
projection does. Before 0.19, it raised `pydantic.ValidationError`. The change
covers every field of a process manager, including a field this release does
not change. Catch `protean.exceptions.ValidationError` and read its `messages`
in place of `pydantic.ValidationError` and its `errors()`.

### How to migrate

Declare each field whose empty value is valid with `field(min_length=0)`, or
give a collection field a default factory:

```python
# fragment
caption: str = field(min_length=0)                # accepts ""
nick: str = field(default="", min_length=0)       # was nick: str = ""
slots: list[str] = field(min_length=0)            # accepts []
tags: list[str] = field(default_factory=list)     # accepts [], defaults to []
```

For a field that a plain mixin annotates, add the declaration to the mixin or to
the element class.

`field(min_length=0)` on `slots` sets the list's minimum length to 0, and each
item still refuses `""`. Declare `slots: list[str | None]` when an item may be
empty.

`items: list[Money] = field(default_factory=list)` declares a list of value
objects that accepts `[]`.

For stored data, declare `field(min_length=0)` on each field whose stored
values hold an empty value. Or write an
[upcaster](../evolving-events.md) for each stored event, or a data
migration for each table, that replaces the empty value.
