---
section: true
order: 540
checklist: migrate-data
---
## An event-sourced rebuild checks the state after the last event

In 0.18, every field of an event-sourced aggregate started a rebuild with `None`.
Now each field starts with one of these values:

- **Identifier:** `None`, even when it has a constant default.
- **Field with a constant default:** That default. A `ValueObjectList` field starts
  with `None`, as in the constructor.
- **Field with `default_factory=list`, `set` or `dict`:** An empty collection.
- **Any other field:** `None`. Protean does not call its factory.

After the last event, Protean runs every field check and every `post` invariant
once, on the aggregate and its child entities. A field that refuses `None` and
still holds `None` raises `ValidationError`:

```
{'placed_on': ['holds `None` after the last event, and the field does not accept `None`. The creation event must carry it, and its `@apply` method must set it']}
```

`raise_()` refuses the same field at the first event of a new aggregate, with
"after the first event" in the message. It then runs every field check and every `post`
invariant on the state that the event gives a blank aggregate. When a check fails,
Protean saves no event. Protean sets a `timestamp()` field from the event's time, so no
event needs to carry it.

### Who is affected

- **Unset required field:** The creation event or its `@apply` method leaves out a
  field that refuses `None`, or leaves out the identifier, even one with a constant
  default.
- **Field filled by a factory:** A field that refuses `None` takes its value from a
  generator or from a `default_factory` other than `list`, `set` or `dict`, and no
  `@apply` method sets it.
- **Stored state that breaks a rule:** The state after the last event breaks a
  `post` invariant or a field check.
- **Load at a past version:** `at_version` and `as_of` check the state after the last
  event they apply. A past state that breaks a rule raises, even when the latest
  version passes.
- **Invariant that reads the clock:** A `post` invariant such as "`until` is in the
  future" passes on one day and fails on a later one, with no new event. Move the rule
  to the method that raises the event, or to a `pre` invariant.
- **Event that clears a required link:** An `@apply` method sets a required link to
  another aggregate, such as `customer_id: str`, to `None`. `raise_()` now raises
  `ValidationError`, and so does a load of a stream that ends with the link cleared.
  Annotate the link `str | None`, or keep its value.
- **New field with a factory on a pruned stream:** A stored snapshot lacks a field whose
  factory is not `list`, `set` or `dict`. Protean discards the snapshot, and the load
  raises `ObjectNotFoundError` because the early events are gone. Give the field a
  constant default, or make it optional with no factory, and set its value from an event.
- **Test that gives incomplete events:** `given(Order, event).process(command)` loads
  the aggregate from the given events. It raises `ValidationError` when they leave a
  required field unset or break a rule. Give events that carry every required field.
- **Value that only the constructor holds:** The constructor gets a value that a `post`
  invariant needs, and the creation event leaves the value out. `raise_()` raises the
  invariant's error at the creation event. Carry the value on the event.
- **Default that fails its own field's check:** A field such as
  `retries: int = field(default=0, min_value=1)` raises `IncorrectUsageError` when
  Python creates the class. Change the default.
- **State that needs two events:** An aggregate that is valid only after its second
  event raises at the first one, inside an `atomic_change` block too. Carry the values
  of both events on the creation event.
- **Handler that expects `None`:** An `@apply` method treats `None` in a field with
  a default as "not set yet".
- **Creation handler with a side effect:** `raise_()` runs the first event's `@apply`
  method twice when the aggregate already holds other values, such as an identifier
  passed to its constructor. The first run is on a blank aggregate. Move a side effect,
  such as a counter or a log line, out of the `@apply` method. An event enricher also
  runs twice for an event that this method raises.
- **Creation handler that reads the identifier:** The identifier reads as `None` in
  the first event's `@apply` method until the method assigns it, as on a load. Read
  the identifier from the event.
- **Creation event that sets a status:** On an aggregate from `_create_new()`, the
  status field starts with its default. A creation event that sets a state with no
  transition from the default raises `ValidationError`. Add the transition to the map,
  or remove the default and set the first state in the creation event.
- **Validator that reads other fields:** A `@field_validator` runs on a default with
  no other field in `info.data`, so its result can differ from the constructor's.
  A load from a snapshot runs the validator with the other fields present, so it can
  also differ from a full replay. Carry the value on the creation event.
- **Code that the final check cannot run:** The final check builds a copy of the
  aggregate from its `to_dict()` values and its links. A load and the creation event
  raise when code of the class fails on that copy. The table lists the cases.

| Code of the class | Why the copy fails | Fix |
| --- | --- | --- |
| A `post` invariant that compares an optional field, such as `self.limit < 0` | The field holds `None` and Python raises `TypeError` | Test for `None` first |
| A child entity's `post` invariant that reads a field of `self._root` | `_root` is `None` when the check runs, and Python raises `AttributeError` | Move the rule to an invariant of the aggregate |
| A `post` invariant that reads `_version`, `_events` or a private attribute | The copy holds no events and no private attributes | Read declared fields only |
| An `__init__` with named parameters | The copy passes the stored fields by name, and Python raises `TypeError` for one the signature leaves out | Accept `**kwargs` and pass them to `super().__init__()` |
| A `to_dict()` override that adds a key, or drops a required field or the identifier | The copy refuses the added key or lacks the dropped field. A dropped child entity field passes | Return the keys of `super().to_dict()` |
| A validator that refuses its own result | The check runs the validator on the value it returned | Accept the result as input |

[`protean upgrade --check`](../../reference/cli/upgrade.md#old-forms-the-command-only-reports)
reports a declared field that refuses `None`, holds `None` during replay and has no
`@apply` method that assigns it. A required child entity such as `head: OrderItem` is
one such field. The finding has the code `EVENT_SOURCED_FIELD_NOT_APPLIED`.

### Carry the field on the creation event

Before, the event left out `placed_on`, and a rebuilt order held `None` in it:

```python
# fragment
class OrderPlaced(Event, part_of="Order"):
    order_id: str
    customer_name: str


class Order(Aggregate, event_sourced=True):
    customer_name: str
    placed_on: datetime.date = field(default_factory=datetime.date.today)
    retries: int = 3

    @apply
    def placed(self, event: OrderPlaced) -> None:
        self.customer_name = event.customer_name
```

After, the event carries `placed_on`, and the `@apply` method sets it and the
identifier. No event needs to carry `retries`, because its default is a constant:

```python
--8<-- "reference/migration/v0-19/002/domain.py:after"
```

### Fix the events already stored

A stored event does not hold the new field. Bump the event's `__version__` and
register an [upcaster](../consume-state/event-upcasting.md#scenario-1-adding-a-new-required-field)
that adds the field to the older version. When a stored event carries the value
and the `@apply` method leaves it out, change only the `@apply` method.

`protean snapshot create --aggregate=Order` replays every stored order. It logs a
warning for each stream that fails the check, with the identifier and the fields.

### Rebuild the snapshots written by 0.18

A snapshot now stores each link to another aggregate, such as `customer_id`. It
leaves out a child entity's optional link to its parent. A snapshot written by 0.18
holds no link that the 0.18 code declared as a `Reference`. A load from it gives
`None` in an optional link, unless a later event sets it. Protean discards such a
snapshot when the link is required, and replays the stream.

A 0.18 snapshot also holds `None` in an optional field with a default, such as
`limit: int | None = 10`, when no event set the field. A load from it gives `None`,
and a replay of the events gives 10. When a later event's `@apply` method or an
invariant needs the missing value, the load raises.

Run `protean snapshot create --aggregate=Order` for each event-sourced aggregate
that has an optional link or an optional field with a default. The new snapshots
hold the values of a full replay.

### Read an unset `ValueObjectList` as `None`

`to_dict()` returns `None` for a `ValueObjectList` field that holds no value. In 0.18,
it raised `TypeError`. Update code that catches the `TypeError`.
