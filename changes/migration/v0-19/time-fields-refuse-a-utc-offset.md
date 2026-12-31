---
section: true
order: 410
checklist: migrate-data
---
## `time` fields refuse a UTC offset

A `datetime.time` field accepted a `time` with a `tzinfo`. In Protean 0.18, each
database treated the value differently:

- **PostgreSQL**: The adapter stored the offset as text in a `VARCHAR` column.
- **SQL Server**: The save dropped the offset with no error.
- **SQLite and Elasticsearch**: Every save of a `time` failed, with or without an
  offset.

A `time` field that an element class declares, or takes from a plain mixin's
`field()`, now holds only a time with no `tzinfo` or UTC offset:

```python
# fragment
class Shop(Aggregate):
    opens: time


Shop(opens=time(9, tzinfo=UTC))
# ValidationError: {'opens': ['A `time` field takes a time with no `tzinfo` or UTC offset. Pass a naive `time`, and keep the time zone in a field of its own']}
```

The rule covers `time`, `list[time]`, `set[time]` and `dict[str, time]`, with or
without `| None`, on every kind of element. A plain value over a
field inherited from another Protean element, such as `opens = time(1)` on a plain
mixin,
[replaces only the default](#a-plain-value-over-an-inherited-field-keeps-the-fields-rules).

The rule skips a field that the element takes from a Pydantic model that is not a
Protean element, and a field that a plain mixin annotates without `field()`. A
query on such a field accepts the values that the field holds. To apply the rule,
declare the field on the element class.

These uses now raise too:

- Text with an offset, such as `"09:00:00Z"`, raises `ValidationError` when the
  field or an `update_all()` takes it.
- A number, such as `3600`, raises `ValidationError` when the field or an
  `update_all()` takes it. The field read it as seconds after midnight UTC.
- A `time` with a `tzinfo` in a repository query's filter or in an
  `update_all()` raises `ValidationError`.
- When an element class or a plain mixin's `field()` declares a `time` field by
  its annotation, a default or choice with a `tzinfo` raises
  `IncorrectUsageError`. The error comes as Python creates the class, or at
  `domain.init()` when the annotation holds a name that Python cannot resolve
  while it creates the class. A default skips this check when the field has a
  `before`, `wrap` or `plain` Pydantic validator. When you build an instance with
  the default, an aware `time` that a `before` validator returns, or that a `wrap`
  validator passes to its handler, raises `ValidationError`. A `plain` validator
  replaces the check, so the field keeps the value that the validator returns.
- A `List` whose `content_type` names `time` in a string, such as
  `List(content_type="time")`, or in a `type` statement that Python cannot
  evaluate while it creates the class, refuses these values after
  `domain.init()`. A plain value that breaks the rule
  and replaces the default of an inherited field of this kind raises
  `IncorrectUsageError` at `domain.init()`. The exception for a field with a
  Pydantic validator, in the item above, applies to this value too.

### Keep the time zone in its own field

```python
# fragment
class Shop(Aggregate):
    opens: time
    time_zone: str = field(max_length=64)


Shop(opens=time(9), time_zone="Europe/Paris")
```

Replace a number of seconds with a `time`, such as `time(1)` for `3600`.

### Convert a PostgreSQL column that holds `time` text

Protean 0.18 created a `VARCHAR` column for a `time` field on PostgreSQL. Protean
now creates a `TIME` column.

Until you convert the old column:

- **Filters**: A filter on the field fails with `operator does not exist`.
- **A field that refuses an offset**: A row with an offset fails to load.
- **A field that skips the rule**: A row with an offset such as
  `09:30:00+05:30` loads and keeps the offset. A row with an offset that has no
  minutes, such as `09:30:00+00`, fails to load.

To convert the column:

1. When the offsets matter to your application, copy each one to the field that
   holds the time zone. The next step removes them.
2. Convert the column with the
   [PostgreSQL statement for a `time` column](#convert-time-and-timedelta-columns-on-postgresql).

The column of a value object's `time` field, such as `window_opens`, needs the
same statement. For the `VARCHAR[]` column of a `list[time]` field, see
[Convert the column](#convert-a-list-or-set-column-on-postgresql).

### Remove the offset from event text

Protean 0.18 could not store a `time` in an event or a command, so an event could
carry one only as text, in a `str` field. When an `@apply` method assigns that
text to a `time` field that the aggregate class declares, text with an offset now
raises `ValidationError` and the aggregate fails to load. Write an
[upcaster](../evolving-events.md) for the event that removes the offset.
