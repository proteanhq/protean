---
section: true
order: 400
checklist: migrate-data
---
## `datetime` fields hold UTC-aware values {#datetime-fields-hold-utc-aware-values}

A `datetime` field kept the value it was given. A naive value stayed naive, and
an aware value kept its offset. SQLite, MySQL, MariaDB and SQL Server returned a
UTC-aware value on load. PostgreSQL returned a naive value, and the memory
provider returned what was saved. A value read after a load could then differ
from the same value before the save. A field that declared naive `choices`
rejected the aware value that SQLite, MySQL, MariaDB or SQL Server returned on
load.

A `datetime` field now holds every value as a UTC-aware `datetime`. The field
reads a naive value as UTC and converts an aware value to UTC. A naive string,
such as `"2026-01-01T09:00:00"` in a stored event payload, is read as UTC too.
`date` fields are unchanged. Among the fields that an element class declares, or
takes from a plain mixin's `field()`, the rule covers these, with or without
`| None` on the field:

- a field annotated `datetime`
- each element of a `list[datetime]` or `List(content_type=DateTime())` field
- each item of a `set[datetime]` field
- each value of a `dict[str, datetime]` field
- each item of a `list[datetime | None]` or `set[datetime | None]` field, and
  each value of a `dict[str, datetime | None]` field, where `None` stays `None`
- each `datetime` in a `List()` field whose `content_type` is one of the list,
  set or dict types above, such as `List(content_type=set[datetime])`

The rule skips a field that the element takes from a Pydantic model that is not a
Protean element, and a field that a plain mixin annotates without `field()`. To
apply the rule, declare the field on the element class.

A plain value over a field inherited from another Protean element, such as
`at = datetime(2026, 1, 1)` on a plain mixin,
[replaces only the default](#a-plain-value-over-an-inherited-field-keeps-the-fields-rules).

The rule also covers the fact event class of an aggregate with
`fact_events=True`. It covers the value objects that the class holds for child
entity fields too.
The copy of a declared field follows the rule of that field, so the copy of a field
that skips the rule skips it too. One copy differs. When a
Pydantic model types a field with a
[shared field type](../../reference/fields/defining-fields.md#shared-field-types), such as
`type Moment = datetime`, the field skips the rule and its copy follows it.

The copy of a [`@computed`](../../reference/fields/defining-fields.md#computed-fields) field
follows the rule of a field declared with the method's return type. The copy of a
value object field applies this to the `@computed` methods of its value object.
The aggregate, entity or value object keeps each `datetime` that the method
returns as given. To read the same value from both, return a UTC-aware
`datetime`.

The save of an aggregate with `fact_events=True` now raises `ValidationError`
when a `@computed` method returns a `datetime` outside the supported range in
UTC. The save also raises it when a returned set has fewer items than the
`min_length` of its type, after equal instants count as one.

A fact event stored before the upgrade can hold a naive `datetime`. A projector
now reads that value as UTC when the copy follows the rule. In a projector that
compares it with a naive value, compare with an aware value instead. The value
of a copy that skips the rule stays naive.

```python
# fragment
meeting = Meeting(at=datetime(2026, 1, 1, 9))
meeting.at
# datetime.datetime(2026, 1, 1, 9, 0, tzinfo=datetime.timezone.utc)

meeting = Meeting(slots=[datetime(2026, 1, 1, 11, tzinfo=timezone(timedelta(hours=2)))])
meeting.slots
# [datetime.datetime(2026, 1, 1, 9, 0, tzinfo=datetime.timezone.utc)]
```

`update_all()` and `claim()` convert each `datetime` in the list, set and dict
fields above to UTC before they store it. A filter on one of these fields
converts each `datetime` in its value the same way. Each of them also parses text
inside the collection, such as `["2026-01-01T09:00:00"]`, as the field does.

SQLite, MySQL, MariaDB and SQL Server store a list, a set or a dict as JSON
text. A row saved before the upgrade can hold a `datetime` there with no offset,
or with an offset other than UTC. The row loads in UTC, but an `exact` or `in`
filter on the list, set or dict field does not find it.

The check of a `unique=True` field compares the same text, so it does not find
the row either. A new row with the same instants then saves as a duplicate.
Rewrite the rows of a unique field before the upgraded application writes to the
table.

A stored `datetime` that falls outside the supported range in UTC, such as
`9999-12-31T23:59:59-05:00`, fails to load. Correct its text in the database
before you rewrite the rows.

A stored fact event fails to load when a field that follows the rule holds such a
value. It also fails to load when a set field has fewer items than its
`min_length`, after equal instants count as one. Correct the stored payload and
its checksum, as [the entry on boolean values](#float-and-integer-fields-reject-a-boolean)
describes.

To rewrite the text of a `slots` list:

1. If the field is unique, list the rows that hold the same instants. The
   database refuses the second row of such a group when the script in step 2
   saves it. Change or delete the extra rows first.

    ```python
    # fragment
    from collections import defaultdict

    with domain.domain_context():
        ids = defaultdict(list)
        for meeting in domain.repository_for(Meeting).query.limit(None):
            if meeting.slots is not None:
                ids[tuple(meeting.slots)].append(meeting.id)
        print([group for group in ids.values() if len(group) > 1])
    ```

    For a set field, use `frozenset(meeting.slots)` as the key. For a dict
    field, use `frozenset(meeting.slots.items())`.

2. Assign the field a copy of its value and save each row. The script skips a
   row that holds the JSON value `null`, which loads as `None`.

    ```python
    # fragment
    with domain.domain_context():
        repository = domain.repository_for(Meeting)
        for meeting in repository.query.filter(slots__isnull=False).limit(None):
            if meeting.slots is None:
                continue
            meeting.slots = list(meeting.slots)
            repository.add(meeting)
    ```

    For a set field, use `set(meeting.slots)`. For a dict field, use
    `dict(meeting.slots)`. A value object is immutable, so for a collection
    inside one, build a new value object from its values and assign it to the
    aggregate's field.

Python raises `TypeError` when it compares a naive `datetime` with an aware one
using `<` or `>`. Code that compares a field with a naive value, such as
`datetime.now()`, now raises:

```python
# fragment
if meeting.at < datetime.now():
    ...
# TypeError: can't compare offset-naive and offset-aware datetimes
```

Compare with an aware value instead:

```python
# fragment
from datetime import UTC, datetime

if meeting.at < datetime.now(UTC):
    ...
```

An `==` comparison between a naive and an aware value raises no error and
returns `False`. Check each `==` against a `datetime` field too.

A field declared with `default_factory=datetime.now` gets the host's local time,
and the field reads it as UTC. The same holds for a 0.18 field with
`default=datetime.now`. Declare
`at: datetime = field(default_factory=lambda: datetime.now(UTC))` instead.

A field with `datetime` choices reads a naive choice as UTC. So
`at: datetime = field(choices=[datetime(2026, 1, 1, 9)])` accepts 09:00 UTC, the
same instant at another offset, and the naive value. Protean lists each choice as
UTC-aware in the JSON schema (`"2026-01-01T09:00:00Z"`) and in the IR
(`"2026-01-01T09:00:00+00:00"`). A committed `.protean/ir.json` goes stale when it
lists a datetime choice that is naive or not in UTC, so regenerate it. A field with
datetime `choices` now also accepts a string, such as
`"2026-01-01T09:00:00+00:00"`, that parses to one of the choices. A timestamp, such
as `0`, still fails the choice check.

PostgreSQL now stores a `datetime` value in UTC, whatever the session time
zone, and returns it UTC-aware on load. The column definition is unchanged.
PostgreSQL used to store an aware value in the session's time zone, and a
naive value unchanged. A row written from an aware value in a session outside
UTC holds that zone's local time, and is now read as UTC. Stop every writer,
then convert those rows once. When every row in a column was written from an
aware value in one zone, this statement converts `placed_at` on an `orders`
table from `Asia/Kolkata` to UTC:

```sql
UPDATE orders
SET placed_at = (placed_at AT TIME ZONE 'Asia/Kolkata') AT TIME ZONE 'UTC';
```

The column does not record whether a row came from a naive or an aware value,
or from which session zone. When a column mixes them, identify the affected
rows from the application's history first, and convert only those rows, each
from its own zone.
