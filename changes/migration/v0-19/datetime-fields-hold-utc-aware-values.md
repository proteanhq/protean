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
[`datetime`](../../reference/fields/simple-fields.md#datetime) lists the fields and the collections that
the rule covers, and the fields that it skips. [`list`](../../reference/fields/container-fields.md#list)
covers a collection of `datetime | None`.

A plain value over a field inherited from another Protean element, such as
`at = datetime(2026, 1, 1)` on a plain mixin,
[replaces only the default](#a-plain-value-over-an-inherited-field-keeps-the-fields-rules).

The rule also covers
[the fact event class](../../reference/fields/simple-fields.md#datetime) of an aggregate with
`fact_events=True`.

The save of such an aggregate now raises `ValidationError` for some values that a
[`@computed` method returns](../../reference/fields/defining-fields.md#computed-fields), such as a
`datetime` outside the supported range in UTC.

A fact event stored before the upgrade can hold a naive `datetime`. A projector
now reads that value as UTC when the copy follows the rule. In a projector that
compares it with a naive value, compare with an aware value instead. The value
of a copy that skips the rule stays naive.

```python
# fragment
meeting = Meeting(at=datetime(2026, 1, 1, 9))
meeting.at
# datetime.datetime(2026, 1, 1, 9, 0, tzinfo=datetime.timezone.utc)
```

`update_all()`, `claim()` and a filter now
[convert each `datetime` in a list, set or dict field](../../reference/fields/simple-fields.md#datetime)
the same way.

SQLite, MySQL, MariaDB and SQL Server store a list, a set or a dict as JSON
text. A row saved before the upgrade can hold a `datetime` there with no offset,
or with an offset other than UTC. The row loads in UTC, but an `exact` or `in`
filter on the list, set or dict field does not find it.

A stored `datetime` that falls outside the supported range in UTC, such as
`9999-12-31T23:59:59-05:00`, fails to load. Correct its text in the database
before you rewrite the rows.

A stored fact event fails to load when a field that follows the rule holds such a
value. It also fails to load when a set field has fewer items than its
`min_length`, after equal instants count as one. Correct the stored payload and
its checksum, as [the entry on boolean values](#float-and-integer-fields-reject-a-boolean)
describes.

To rewrite the text of a `slots` list, assign the field a copy of its value and
save each row. The script skips a row that holds the JSON value `null`, which
loads as `None`.

When the field was unique in 0.18, drop its constraint first, as
[Replace a unique list or set field in an existing table](#replace-a-unique-list-or-set-field-in-an-existing-table)
shows. With the constraint in place, the save fails for the second of two rows that
hold the same instants.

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
`dict(meeting.slots)`. A value object is immutable, so for a collection inside
one, build a new value object from its values and assign it to the aggregate's
field.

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

A field declared with `default_factory=datetime.now`, or a 0.18 field with
`default=datetime.now`, now
[reads the host's local time as UTC](../../reference/fields/simple-fields.md#datetime). Declare
`at: datetime = field(default_factory=lambda: datetime.now(UTC))` instead.

A field with `datetime` choices now reads a naive choice as UTC, and the JSON schema and
the IR [list each choice in UTC](../../reference/fields/simple-fields.md#datetime). A committed `.protean/ir.json` goes stale when it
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
