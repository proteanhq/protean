# Compatibility Reference

Reference documentation for Protean's IR compatibility checking system, the
rules that classify changes as safe or breaking, and the deprecation lifecycle.

For the how-to guide on setting up compatibility checks, pre-commit hooks,
and CI integration, see
[Compatibility Checking](../../guides/compatibility-checking.md).

---

## Breaking change rules

Protean classifies changes to persisted domain elements using these rules:

| Change | Classification |
|--------|---------------|
| Add optional field (or with default) | Safe, unless it moves an event's Protobuf field number (see the `field_number_changed` row). The Avro verdict is not `BACKWARD` when the field's [Avro schema has no default](../cli/schema.md#optional-fields), unless an upcaster covers the version bump of its event. |
| Add a `timestamp()` or `auto()` field to a [saved element](#stored-names) | Safe (`optional_field_added`). A load raises `ValidationError` for each stored row with no value in the field, so [fill the column](../../guides/migration/v0-19.md#correct-the-stored-data) with a data migration. |
| Add required field without default | **Breaking** |
| Remove field from any persisted element | **Breaking** |
| Remove a field deprecated past its removal version | Safe (expected removal), unless it moves an event's Protobuf field number (see the `field_number_changed` row) |
| Remove a field from an event-sourced aggregate that declares the name `reserved` | Safe (`reserved`) |
| Rename a field of a command, an event, a value object, or an event-sourced aggregate and its entities via [`renamed_from`](../fields/arguments.md#renamed_from), same type | Safe (`field_renamed`), unless the rename also changes the value type of a `List`, `Set` or `Dict` field or a value-object collection, changes a `Decimal` field's precision or scale in a breaking way, makes a field check stricter or adds or changes a validator on any of these elements except a command, stops a field other than one of the kind `reference`, such as the link to a parent, or the items of a collection field, from accepting `None` with no change to its `Decimal` shape (see the rows below), or moves an event's Protobuf field number (see the `field_number_changed` row) |
| Rename a field of a [saved element](#stored-names) and keep its stored name | Safe (`field_renamed`), unless a row below rates another change to the field as breaking |
| Change the stored name of a saved element's field, by a rename or in its database model | **Breaking** (`stored_name_changed`) |
| Change the table name of a saved element | **Breaking** (`stored_name_changed`) |
| Rename an entity field when a fact event holds an unregistered [value object built from the entity](#value-objects-built-from-an-entity) | **Breaking** (`field_removed`) on the fact event, with or without `renamed_from` |
| Rename a field *and* change its type | **Breaking** (`field_type_changed`) |
| Change field type | **Breaking** |
| Raise a `Decimal` field's `precision`, same `scale`, or remove the `precision` of a field that has no `scale` in an IR built before Protean 0.19 | Safe (`field_precision_widened`) |
| Lower or add a `Decimal` field's `precision`, or change, add or remove its `scale` | **Breaking** (`field_type_changed`) |
| Add a value type to a `List`, `Set` or `Dict` field | **Breaking** (`field_type_changed`) |
| Change the value type of a `List`, `Set` or `Dict` field or a value-object collection | **Breaking** (`field_type_changed`) |
| Remove a `List`, `Set` or `Dict` field's value type | **Breaking** (`field_type_changed`) |
| Make a field, or the items of a collection field, accept `None`, unless the field is `@computed` in the newer IR | Safe (`field_made_nullable`) |
| Stop a field other than one of the kind `reference`, such as the link to a parent, or the items of a collection field, from accepting `None`, with no change to its type, value type or `Decimal` shape, unless the field is `@computed` in the newer IR | **Breaking** (`field_made_non_nullable`) |
| Turn a field into a [`@computed`](../fields/defining-fields.md#computed-fields) field of the same type, or change whether a `@computed` field accepts `None` | No nullability entry: the column accepts `None`, and a load ignores the stored value |
| Make a [field check](#field-checks-validators-and-invariants) stricter: a length, bound, `pattern`, `choices` or `unique` | **Breaking** (`field_check_tightened`) |
| Make a field check looser, or remove a field's validator | Safe (`field_check_loosened`) |
| Add a validator to a field, or change its arguments or source | **Breaking** (`field_validator_changed`) |
| Add an invariant | **Breaking** (`invariant_added`) |
| Change an invariant's source | **Breaking** (`invariant_changed`) |
| Remove an invariant | Safe (`invariant_removed`) |
| Remove a persisted element | **Breaking**, unless the next row applies |
| Remove a persisted element deprecated past its removal version | Safe (expected removal). An entity, value object, command, event or database model removed with its aggregate or projection needs its own `deprecated`. |
| Add a new element | Safe |
| Move an element to another cluster or projection, or a value object between a cluster and the IR's [`value_objects`](../ir-specification.md#unplaced-value-objects) section | **Breaking** (`element_removed`, beside a safe `element_added`), even when the element is deprecated past its removal version |
| Visibility public to internal | **Breaking** |
| Visibility internal to public | Safe |
| Change `__type__` string | **Breaking** |
| Event version bump covered by a registered upcaster | Safe (mitigated) |
| Turn event sourcing on or off for an aggregate | **Breaking** (`event_sourcing_changed`) |
| Move an event-sourced aggregate's `stream_category` | **Breaking** (`stream_category_changed`) |
| Point an event-sourced aggregate's identity at another field | **Breaking** (`identity_field_changed`) |
| Drop an `@apply` handler while its event survives | **Breaking** (`apply_handler_removed`) |
| Drop a name from an event-sourced aggregate's `reserved` | **Breaking** (`reservation_removed`) |
| Add, remove or rename an event's field so that a field it keeps gets a different Protobuf field number, without a `__version__` bump | **Breaking** (`field_number_changed`). Protean numbers an event's Protobuf fields in sorted name order, and the numbers must not change within one `__version__`. To fix it, bump `__version__` and register an upcaster for the old version, which may return the payload unchanged. To land the change on purpose, see [Landing a deliberate breaking change](../../guides/compatibility-checking.md#landing-a-deliberate-breaking-change). |

Most of these rules apply to every persisted element: aggregates, entities,
value objects, commands, events, database models, and projections. Some rows
are the exception. The three rows on stored names and table names are checked
on [saved elements](#stored-names) only. The rows on field checks and validators
are checked on aggregates, entities, value objects and events. The rows on
invariants are checked on aggregates, entities and value objects. The five rows above the last one, and
the `reserved` field-removal row, read attributes only an aggregate has, so they
are checked on event-sourced aggregates and nowhere else. The last row, `field_number_changed`,
is checked on events only, and only on an event's own fields. A field change
inside a value object the event holds can move the numbers in that value
object's nested message, and the check does not report it. Events the
framework generates, such as fact events and process-manager transition
events, are not checked, because nobody can bump their `__version__`. The check runs whether or not the project generates Protobuf
schemas. A field added, removed or renamed on a command, aggregate,
entity, value object or projection can still move that element's Protobuf field
numbers, and the check does not report it.

### Value objects built from an entity

Protean builds a value object from each child entity for a fact event. It also
builds one for a fact event field that holds a value object with a
[`@computed`](../fields/defining-fields.md#computed-fields) method. When the domain does not register
that value object, the IR records its fields on the fact event field that holds it.
The report then rates a change to those fields on the fact event, under a path such
as `items.quantity`. A required field added to `Item` is a
breaking `required_field_added` for `items.<field>` on the fact event, and one on
the `Item` entity.

The built value object drops `renamed_from` and `deprecated` from each entity field. A
field renamed on the entity with `renamed_from` is a removed field and an added field
there, and the removal is breaking. The report reads `deprecated` from the entity
itself, so removing a deprecated field from the entity gets the same rating on the
fact event.

When a fact event field gets another value object class, and at least one of the two
classes is such an unregistered value object, the report compares the fields of the
two classes. It does so for a list, set or dict too. A field that only the old class
has is a breaking `field_removed`, such as `address.zip` on the fact event.

The report compares these fields only when both IRs record them. An IR from
Protean 0.18 does not.

### Stored names

A saved element is an aggregate, an entity of an aggregate, or a projection.
An aggregate that is event-sourced in either IR, and its entities, are not
saved elements. A repository reads a saved element by the stored name of each
field. The stored name is the column in a table or the key in a document. A
[database model](../../guides/change-state/database-models.md#renaming-a-stored-column)
can give a field its stored name. A field annotated with its type, such as
`name: str`, is stored under its own name when no database model renames it. The
link to a parent is stored under the name of the link, such as `order_id`. An
attribute of a single value object field is stored under the names of the field
and the attribute, such as `address_city`.

An annotated field that holds child entities, such as `items: list[Item]`, has no
stored name. A rename of that field with `renamed_from` is a safe `field_renamed`.

| Change to a saved element | Classification |
|---------------------------|----------------|
| Rename `name` to `full_name`, and a database model stores `full_name` as `name` | Safe (`field_renamed`) |
| Rename `name` to `full_name` with `renamed_from`, and no database model keeps `name` | **Breaking** (`stored_name_changed`) |
| Rename `name` to `full_name` with neither | **Breaking** (`field_removed`, and `required_field_added` when `full_name` is required and has no default) |
| Swap the names of `name` and `label`, with `renamed_from` on both fields, and no database model keeps the old stored names | **Breaking** (`stored_name_changed` for each field) |
| Give `name` another stored name in the database model | **Breaking** (`stored_name_changed`) |
| Give the link of a child, such as `order_id`, another stored name in the database model of the child | **Breaking** (`stored_name_changed`, for the child's `reference` entry of the parent) |
| Rename an attribute, with `renamed_from`, of a value object that the element holds in a list, set or dict | **Breaking** (`stored_name_changed`, for the key in the stored document) |
| Change `schema_name` in the database model | **Breaking** (`stored_name_changed`) |

An attribute of a single value object field, such as `address.city`, has a stored
name of its own. The check compares it by the same rules. An attribute renamed
without `renamed_from` is also a breaking `field_removed` on the value object.
When two attributes of one value object swap names, the check does not report
that their stored names changed.

When a single value object field of a saved element gets another value object
class, and the domain registers both classes, the check compares the attributes
of the two classes on the element. It reports a lost attribute as a breaking
`field_removed`, such as `address__zip`. It rates an added attribute, or one that
changes its type or a [field check](#field-checks-validators-and-invariants), as
it rates a field. A renamed field that loses an attribute this way gets no safe
`field_renamed`.

The check compares two registered classes on saved elements only. On an event, a
command, a value object or an event-sourced aggregate, it reports no attribute
that the new registered class drops or changes. So an attribute with a lower
`max_length` in the new class gives no entry there. When either class is an
unregistered one built from an entity, the rule in
[Value objects built from an entity](#value-objects-built-from-an-entity)
applies.

When a list, set or dict of value objects gets a class with another class name,
the check reports a breaking `field_type_changed` for the field. For two
registered classes, the check compares only the class name there. So it reports
no `field_type_changed` when the new class has the same name and comes from
another module.

Two fields can swap names, each with the other's name in `renamed_from`. Three
or more fields can swap in a circle. When at least one of those `renamed_from`
names is new since the old IR, the check also compares each old field with the
field that now names it. When both IRs declare all of them, the check compares
each field only with the old field of the same name. So when two fields swap
back and add no `renamed_from`, it reports a `stored_name_changed` only for a
name that a database model now stores under another name.

When `name` is a `str` and `label` is an `int` on both sides, a swap that
adds a `renamed_from` reports a breaking `field_type_changed` for each field,
even when a database model keeps both stored names. Outside a swap, a field that
is still in the element keeps its own data. The check then ignores its name in
another field's `renamed_from`.

The check compares each database model of the element separately. When one model
keeps the stored name and another changes it, the report holds a safe
`field_renamed` entry and a breaking `stored_name_changed` entry that names the
second model. The check compares a database model that only one IR holds with
the default stored names of the fields in the other IR. A default stored name is
the name a field has with no database model.

The IR records each stored name that differs from the default in the
[`stored_names`](../ir-specification.md) map of a database model.

Protean adds a link to each child entity for its parent. With
`items: list[Item]`, the link is stored under the field's `via`. With no `via`,
it is stored under `<parent>_id`, such as `order_id`. A database model can give
the link another stored name.

The IR records the name that a database model gives a link only in the entry of
that model. When neither IR has a database model for the child, the check reports
no change to the link.
The IR also records a `via` on the parent's field, and `ir diff` lists a changed
`via` as a changed attribute that is neither safe nor breaking.
When only one IR has a model, the check compares it with the attribute that the
other IR records for the link in
[`links`](../ir-specification.md#field-attributes).

A new stored name does not change an Avro schema, which holds the field's own
name. So `stored_name_changed` lowers the Avro verdict only when the field is
also renamed. The verdict then follows the rename. When fields swap names,
`stored_name_changed` does not lower the verdict.

### Fields that accept `None`

The check compares whether a field accepts `None`, and whether the items of a
collection field accept `None`. The IR does not record whether a field of the kind
`reference`, such as the link to a parent, accepts `None`. So the check reports no
`None` change for a field of that kind. It also reports none for a field that is
`@computed` in the newer IR.

| From | To | Classification |
|------|----|----------------|
| `note: str` | <code>note: str &#124; None = None</code> | Safe (`field_made_nullable`) |
| <code>note: str &#124; None = None</code> | `note: str` | **Breaking** (`field_made_non_nullable`) |
| `scores: list[int]` | <code>scores: list[int &#124; None]</code> | Safe (`field_made_nullable`) |
| <code>scores: list[int &#124; None]</code> | `scores: list[int]` | **Breaking** (`field_made_non_nullable`) |

When the same field also changes its type, its value type or its `Decimal`
shape, the check reports no `None` change for it. So a `Decimal` field whose
`precision` is raised and that stops accepting `None` gets only the safe
`field_precision_widened`, although a stored `None` no longer loads.

The Avro verdict is `BACKWARD` for `field_made_nullable` and `FORWARD` for
`field_made_non_nullable`. When `renamed_from` also renames the field, the verdict
for `field_made_non_nullable` is `NONE` if the old field had no default in its Avro
schema. The verdict is also `NONE` when a collection field keeps its name and stops
accepting `None` while its items start to, or the reverse. An example is
<code>scores: list[int] &#124; None</code> changed to
<code>scores: list[int &#124; None]</code>.

### Field checks, validators and invariants

When a repository loads a stored record, Protean runs the field checks and the
`@invariant.post` methods again. When Protean reads a stored event, it runs the
event's field checks again. A stored record or event that breaks one of these
rules no longer loads. When a snapshot breaks one, Protean discards the snapshot
and replays the aggregate's events. When
[`protean eventstore prune`](../cli/data/eventstore.md#protean-eventstore-prune)
has deleted some of those events, the load raises `ObjectNotFoundError`.

Two rules do not stop a load, and the check still reports a stricter one as
breaking:

- Protean does not check `unique` when it loads a record. Two stored records with
  the same value in a `unique` field still load.
- The `@invariant.pre` methods of an aggregate or an entity run before a change.
  A stored record that breaks one loads, and Protean refuses the next change to
  it. A value object never runs an `@invariant.pre` method.

A replay of an event-sourced aggregate runs a field's checks each time an
`@apply` handler assigns that field. A value that breaks a stricter check stops
the replay. After the last event, the replay runs every field check and every
`@invariant.post` method once. An aggregate whose final state breaks a stricter
check or a new invariant no longer loads.

| From | To | Classification |
|------|----|----------------|
| `max_length=100` | `max_length=50` | **Breaking** (`field_check_tightened`) |
| `max_length=50` | `max_length=100`, or no `max_length` | Safe (`field_check_loosened`) |
| no `min_length` | `min_length=1` | **Breaking** (`field_check_tightened`) |
| `min_value=0` | `min_value=1` | **Breaking** (`field_check_tightened`) |
| `min_value=0` | `greater_than=0` | **Breaking** (`field_check_tightened`) |
| `less_than=10` | `max_value=10` | Safe (`field_check_loosened`) |
| no `pattern`, or another `pattern` | `pattern="[A-Z]+"` | **Breaking** (`field_check_tightened`) |
| `choices=["S", "M"]` | `choices=["S", "M", "L"]`, or no `choices` | Safe (`field_check_loosened`) |
| `choices=["S", "M"]` | `choices=["S", "L"]`, or `choices=["S"]` | **Breaking** (`field_check_tightened`) |
| `unique=False` | `unique=True` | **Breaking** (`field_check_tightened`) |
| `unique=False` | `identifier=True` | **Breaking** (`field_check_tightened`) |

The check applies these rules:

- `min_value` and `greater_than` count as one lower bound, and `max_value` and
  `less_than` as one upper bound. When a field has both, the check compares the
  tighter one.
- A changed bound that the check cannot order counts as stricter, such as a
  `datetime.datetime` bound that gains a time zone.
- The order of `choices` does not matter.
- An identifier counts as `unique`.
- Each changed length, bound, `pattern`, `choices` or `unique` gives its own
  entry. A change from `less_than=10` to `max_value=9` is one changed bound.
- When the field's type changes, the check reports the type change alone.
- A string field that declares no `min_length` can carry `min_length` 1 in the
  IR. A field declared as `note: str`, with or without a default or a
  `field()` call, always carries that value. So a change from
  <code>note: str &#124; None</code> to `note: str` reports a breaking
  `field_check_tightened` beside the breaking `field_made_non_nullable`.
- A renamed field is compared with the old field whose data it holds. The entry
  names the new field.

The check matches validators by name, arguments and
[source hash](../ir-specification.md#source-hash). Their order does not matter.
When either side has no hash for a validator or an invariant, the check does not
compare its source. A validator that gets another name reports a breaking
`field_validator_changed` for the new name and a safe `field_check_loosened` for
the old one. The hash covers the source of a validator function or an invariant
method. For a validator object, it covers the class and its base classes outside
the standard library. An edit to any other function that a validator or an
invariant calls does not change the hash, so the check does not report it.

The check does not compare the options of a collection's item type. So it
reports nothing when `Size` loses a member and a field is declared as
`sizes: list[Size]`.

These entries do not lower the Avro verdict, because an Avro schema holds no
field checks and no invariants.

### Fields that use a shared type

The check compares a field that names a
[shared type](../ir-specification.md#shared-types) in `shared_type` by the type and
options that the shared type and the field give together. So a move between a bare type and a
shared type with the same type and options is not breaking. For example, take
`type OrderId = Annotated[str, field(max_length=8)]`. The check reports nothing
when `order_id: str = field(max_length=8)` becomes `order_id: OrderId`.
`protean ir diff` still lists the new `shared_type` of `order_id`, and lists
`OrderId` under `Shared Types`.

A change inside a shared type is classified on each field that takes the changed
key from it. When `OrderId` changes from `str` to `int`, an `order_id: OrderId`
field reports a breaking `field_type_changed`. So does an
`order_id: OrderId = auto(identifier=True)` field. When the `max_length` of
`OrderId` changes from 8 to 6, each `order_id: OrderId` field of an aggregate, an entity, a value object or an
event reports a breaking `field_check_tightened`, and the message names the shared
type. A field that sets its own `max_length` does not take that option from
`OrderId`, so it reports nothing.

The check does not compare the options of a collection's item type. When
`CustomerId` gets a longer `max_length`, a `customer_ids: list[CustomerId]` field
reports no change. `protean ir diff` still lists `CustomerId` under
`Shared Types`.

### Comparing with an older IR

An IR before schema v0.5.0 holds no stored names and does not record whether a
field accepts `None`. When only the left IR is older than v0.5.0, the check
applies these rules:

- The types `Text` and `Status` compare as `String`.
- The type `Identifier` compares as `String`. On an identifier field, it
  compares as the type that the domain's `identity_type` gives.
- The type `Auto` compares as `String`. On the `id` that Protean adds, it compares
  as the type that the domain's `identity_type` gives.
- Any other type or value type that names another value reports a breaking
  `field_type_changed`. Examples are a `uuid.UUID` field that the older IR records as
  `String`, a `list[datetime.time]` field whose value type it records as `time`, and a
  field that holds a value object and that it records as `String`.
- The older IR records no `content_types`, and the check compares the value types
  that each IR records. So a field whose newer entry has `content_types` reports a
  breaking `field_type_changed`, even when its annotation did not change. Regenerate
  the baseline to clear the entry.
- Protean 0.18 recorded a union in a `List` or `Dict` field as `Union`. So an
  unchanged <code>dict[str, int &#124; str]</code> reports a breaking
  `field_type_changed` from 'Union' to 'Integer | String'. Before Python
  3.14, 0.18 recorded only the form `Union[int, str]`, and the IR build failed for
  <code>int &#124; str</code>. Regenerate the baseline to clear the entry.
- Protean 0.18 recorded <code>set[int &#124; str]</code> as a `String` field. So the
  unchanged field reports a breaking `field_type_changed`. Regenerate the baseline
  to clear the entry.
- An identifier of type `Auto` with no `max_length` compares as one with a
  `max_length` of 36 when the newer IR records 36. This rule needs an older IR
  whose domain has the `identity_strategy` `uuid` and the `identity_type`
  `string`, and an identifier with no `increment` option and no default.
- A fact event's copy of the aggregate's identifier never accepts `None`. When it
  copies the `id` that Protean adds, it compares as the type that the domain's
  `identity_type` gives.
- A field accepts `None` in the older IR when it is optional and has no default.
  An identifier, a list of child entities and a field of the kind
  `reference`, such as the link to a parent, never do. The check compares the
  result with the newer IR.
- The older IR records `note: str` and <code>note: str &#124; None</code> with no
  default the same way, as `required`. The check reads both as refusing `None`. So
  an unchanged <code>note: str &#124; None</code> reports a safe
  `field_made_nullable`.
- Protean 0.18 recorded no default for a field with a `default_factory`. So an
  unchanged field of that kind can report a breaking `field_made_non_nullable`, as
  `tags: list[str] = field(default_factory=list)` does. Regenerate the baseline to clear the entry.
- The older IR does not show whether these accept `None`: a field with a default,
  a list of value objects that it does not mark as `required`, and the items of
  every collection. The check reports no `None` change for them.
- The check compares no stored names and no table names. A rename with
  `renamed_from` follows the rule for a command or an event on every element.
- Any other option that the older IR does not record counts as added, so an
  unchanged field can report a breaking `field_check_tightened`. This happens for the
  `max_length` of 36 on an identifier of type `Identifier`, the `choices` of a field
  annotated with an `Enum` of `str` values, and the lengths of a `has_many` field.
  It also happens for the `min_length` of 1 on an annotated field such as
  `note: str` or `tags: list[str]`, and on a required string of a fact event.
  Since 0.19, such an annotated field
  [refuses an empty value](../../guides/migration/v0-19.md#a-str-or-collection-field-refuses-an-empty-value),
  so correct stored empty values first. Then regenerate the baseline to clear
  these entries.
- An older IR records a field annotated with an `Enum` of `int` values as a
  `String`, and the newer IR records it as an `Integer`. So the unchanged field
  reports a breaking `field_type_changed` and no `field_check_tightened`.
- Protean 0.18 recorded each value of a `choices` list as text, such as
  `["1", "2"]` for an `int` field with `choices=[1, 2]`. The newer IR records `[1, 2]`. When
  the two forms differ, an unchanged field reports a breaking
  `field_check_tightened`. This happens, for example, on an `Integer`, `Float`,
  `Boolean` or `DateTime` field. Regenerate the baseline to clear the entry.
- An older schema gave every field that is neither required nor an identifier a `null`
  branch and the default `null` in Avro. A newer schema gives a `null` branch only to
  a field that accepts `None` and to a field of the kind `reference`, such as the
  link to a parent. So an unchanged field such as `count: int = 0`, and an unchanged
  list of child entities, give the Avro verdict `FORWARD`. Neither is breaking.
- Protean 0.18 on Python 3.14 and later recorded the item type of
  <code>tags: list[str &#124; None]</code> as `Union`, and the newer IR records
  `String`. So the unchanged field reports a breaking `field_type_changed`. An item
  type written `Optional[str]` does too, on every Python version. Regenerate the
  baseline to clear the entry.
- Protean 0.18 wrote such an item in Avro as `string`, with no `null` branch. A newer
  schema writes `["null", <type>]`. The Avro verdict of the unchanged field is `NONE`
  in these cases:
    - The field is annotated as a set, such as <code>set[str &#124; None]</code>. 0.18
      wrote the whole set as a `string`.
    - `<type>` is not a `string`, as for <code>list[date &#124; None]</code>. A
      `UUID` item is a `string` with a logical type, which the check ignores.
    - The field refuses `None` and is not required, such as a field with a
      `default_factory`. The newer schema drops the `null` branch of the field itself.

    For any other list or `Dict` field of this kind, the verdict is `BACKWARD`.
- The check compares no validators. It reports an added or removed invariant by
  its name, and does not report a changed one.

When only the right IR is older than v0.5.0, the check compares no stored names,
no table names, no `None` changes and no validators. It compares the value types
that each IR records, and the older IR records no `content_types`. An unchanged
union that the older IR records as `Union` reports a breaking `field_type_changed`
from 'Integer | String' to 'Union'.
The check compares each type as recorded, so an unchanged field that the older IR
records as `Auto`, `Text`, `Status` or `Identifier` reports a breaking
`field_type_changed`. The Avro verdict still counts each field whose `null`
branch, or that of its items or values, differs between the two generated schemas.
Pass the older IR as the left one.

### Decimal precision and scale

A `Decimal` field that stays `Decimal` is compared on its `precision` and
`scale`. A change from another type to `Decimal`, or back, is an ordinary
`field_type_changed`. The table shows a field annotated `decimal.Decimal`.

| From | To | Classification |
|------|----|----------------|
| `field(precision=10, scale=2)` | `field(precision=19, scale=2)` | Safe (`field_precision_widened`) |
| `field(precision=19, scale=2)` | `field(precision=10, scale=2)` | **Breaking** (`field_type_changed`) |
| `field(precision=19, scale=2)` | `field(precision=19, scale=4)` | **Breaking** (`field_type_changed`) |
| Neither option set | `field(precision=19, scale=2)` | **Breaking** (`field_type_changed`) |
| `field(precision=19, scale=2)` | Neither option set | **Breaking** (`field_type_changed`) |

An IR built before Protean 0.19 can hold a `Decimal` field with only `precision`
or only `scale`. When the newer IR adds the missing one, the check reports a
breaking `field_type_changed`. When the newer IR has neither, the result depends on
the older one. An older IR with only `precision` gets a safe
`field_precision_widened`, and one with only `scale` gets a breaking
`field_type_changed`.

Widening is safe because every old value still fits, both in a JSON payload and
in a wider `NUMERIC(p, s)` column. The same rules apply to a field renamed with
`renamed_from`. A widening rename reports `field_precision_widened` beside the
entry for the rename. Any other shape change reports `field_type_changed`. On a
[saved element](#stored-names), the report also holds the entry for the rename,
which is `field_renamed` or `stored_name_changed`. On any other element,
`field_type_changed` replaces `field_renamed`.

The Avro verdict for `field_precision_widened` is `NONE`, even though the report
calls it safe. Avro matches two `decimal` types only when precision and scale
are both equal. A change of visibility from public to internal also gives
two different verdicts: the report calls it breaking, and the Avro verdict is
`FULL`.

### Dict and List value types

A `List`, `Set` or `Dict` field that keeps its collection type is compared on
its value type, which the IR records as `content_type`. A collection of value
objects is compared the same way. A field whose items or values hold more than
one type is compared on every type that the IR records in `content_types`. The
check reports a breaking change when `content_type` or the set of types differs.
Typing an untyped field, or changing its value type, means rows stored before the
change can fail to load. Removing the value type means a reader still on the old
code can reject rows written after it. For a union, dropping a type means stored
rows can fail to load, and adding one means the old code can reject new rows.

| From | To | Classification |
|------|----|----------------|
| `dict[str, Any]` | `dict[str, TierPrice]` | **Breaking** (`field_type_changed`) |
| `dict[str, TierPrice]` | `dict[str, Band]` | **Breaking** (`field_type_changed`) |
| `dict[str, TierPrice]` | `dict[str, Any]` | **Breaking** (`field_type_changed`) |
| `list[str]` | `list[int]` | **Breaking** (`field_type_changed`) |
| <code>dict[str, int &#124; str]</code> | `dict[str, int]` | **Breaking** (`field_type_changed`) |
| <code>dict[str, int &#124; str]</code> | <code>dict[str, str &#124; int]</code> | **Breaking** (`field_type_changed`) |

A reordered union breaks when its `content_type` changes. `content_type` names
the first type in the annotation, so a reorder that keeps the first type gives no
`field_type_changed`. For a `Literal` or an Enum that mixes numbers, it
names the widest type, so `list[Literal[1, 0.5]]` gives `Float`. The Avro and
Protobuf schemas take the item or value type from `content_type` alone.

The message names the value types on each side: "Field 'tier_prices' value type
changed from 'Any' to 'TierPrice'". For a union, it names `content_type` first
and then the other types in sorted order: "Field 'tiers' value type changed
from 'Integer | String' to 'Integer'". When a field renamed with `renamed_from`
also changes its value type, the check reports `field_type_changed`. On a
[saved element](#stored-names), the report also holds the entry for the rename. On
any other element, `field_type_changed` replaces `field_renamed`.

The check compares only the names of the value types. A change that keeps the same
names and the same `content_type` gives no `field_type_changed`. These changes give
no entry:

- A value object swapped for another value object with the same class name
  from a different module.
- A change from one `Enum` to another whose values have the same type, such as
  `list[Size]` to `list[Color]`. The IR records the value type, such as `String`.
- A change inside a nested collection, such as
  <code>dict[str, list[int &#124; str]]</code> to `dict[str, list[int]]`. The IR
  records the value type of both as `list`.
- A change inside a union of whole collections, such as
  <code>dict[str, int] &#124; dict[str, str]</code> to `dict[str, int]`. The IR
  records the value type of the first collection only.
- A change inside a `type` statement that names a whole collection, such as
  <code>type Tags = list[int &#124; str]</code> to `type Tags = list[int]`. The IR
  records no value type for a field annotated `Tags`.

### Published event contracts

`diff_ir()` also checks every published event in its `contracts` section and
lists the breaks in `contracts.breaking_changes`. `diff_ir()` sets
`summary.has_breaking_changes` from that list. The published-contract check
applies the same field rules as the compatibility report: a field type change,
a collection value type change, a breaking `Decimal` precision or scale
change, a field or item that [stops accepting `None`](#fields-that-accept-none),
a [stricter field check, an added validator or a changed
validator](#field-checks-validators-and-invariants), and a required field added without a default. So for a published
event's fields, the two lists flag the same field breaks, with these
exceptions:

- An event version bump covered by an upcaster: the report marks those field
  changes as mitigated, and the contract check does not.
- An event that becomes published in the same diff: the contract check compares
  only events published on both sides, so a field break in that diff is in the
  report alone.
- A field inside a value object the event holds: the report flags it on the
  value object. For a
  [value object built from an entity](#value-objects-built-from-an-entity) that
  the domain does not register, the report flags it on the event. The contract
  check compares only the event's own fields.
- `exclude` in `.protean/config.toml` filters the compatibility report only. A
  contract break on an excluded published event still counts as breaking.
  `protean ir diff` and the `protean-check-compat` hook still print it.
- A change that moves an event's Protobuf field number within one
  `__version__`: the report flags it as `field_number_changed` for every event
  you define and do not list in `exclude`, published or not, and the contract
  check has no matching entry.

The contract check writes these field entries. In the table, the List column
names the key under `contracts` that holds each entry:

| Entry `type` | List | When | Keys |
|--------------|------|------|------|
| `contract_field_type_changed` | `breaking_changes` | A field's type changes, a collection field's value type changes, or a `Decimal` field's shape changes in a breaking way. A field renamed with `renamed_from` carries `renamed_to`; a field that keeps its name does not. | `fqn`, `field`, `left`, `right`, `message`, and `renamed_to` on a rename |
| `contract_field_made_non_nullable` | `breaking_changes` | A field, or the items of a collection field, stops accepting `None`, and the type, value type and `Decimal` shape stay the same. A field that is `@computed` in the newer IR gives no entry. A field renamed with `renamed_from` carries `renamed_to`. | `fqn`, `field`, `left`, `right`, `message`, and `renamed_to` on a rename |
| `contract_field_check_tightened` | `breaking_changes` | A field check gets stricter, or a validator is added or changed, and the field's type stays the same. Each changed length, bound, `pattern`, `choices`, `unique` or validator gives its own entry. `field` holds the new name of a renamed field. `left` and `right` each hold the option, such as `{"max_length": 100}` or `{"identifier": true}`, or the validator's IR entry, and `null` when that side has none. | `fqn`, `field`, `left`, `right`, `message` |
| `contract_required_field_added` | `breaking_changes` | A required field without a default is added | `fqn`, `field`, `message` |
| `contract_field_removed` | `breaking_changes` | A field is removed, no rename claims it, and the next row does not apply | `fqn`, `field`, `classification`, `message`, and `deprecated` when the field was deprecated |
| `contract_field_removed` | `expected_removals` | A deprecated field is removed at or after its removal version. This is not a break. The version comes from `--current-version` on `protean ir diff` and the `protean-check-compat` hook, or from the `current_version` argument of `diff_ir()`. Without a version, the removal is a `premature_removal` in `breaking_changes`. | `fqn`, `field`, `classification` (always `expected_removal`), `deprecated`, `message` |
| `contract_field_renamed` | `renamed_fields` | A field is renamed with `renamed_from`, and the rename gives neither `contract_field_type_changed` nor `contract_field_made_non_nullable`. This is not a break. A rename that also makes a field check stricter gives this entry and a `contract_field_check_tightened`. | `fqn`, `field`, `renamed_to`, `message` |

`protean ir diff` prints the report's breaking changes and
`contracts.breaking_changes` under "Breaking Changes". When the report and
`contracts.breaking_changes` hold the same break (the same event, the same
field, and the same kind of change), `protean ir diff` prints it once, with the
contract message.

### Replay hazards on an event-sourced aggregate

An event-sourced aggregate's authoritative state is a stream of events, rebuilt
by reading that stream and applying the events in it. A snapshot is a
rebuildable cache beside the stream, as
[Snapshots and schema changes](../../guides/change-state/snapshots.md#snapshots-and-schema-changes)
describes. So the checker reports the changes that stop
Protean from rebuilding the aggregate from its stream, even when the
aggregate's fields stay the same.

The stream an aggregate reads is named `f"{stream_category}-{identifier}"`, so
moving the stream category leaves the whole history under the old name. For the
same reason, pointing the identity at another field makes the aggregate read a
stream keyed by a value no writer ever used. Either way a load of an existing
aggregate finds nothing. Turning event sourcing on or off changes where state
lives, and the old state cannot be read the new way. Dropping an `@apply`
handler while its event survives leaves historical events of that type with
nothing to apply them, and the rebuild raises. Dropping a name from `reserved`
makes the earlier removal of that field breaking again. Replay then stops
dropping an assignment to the name and a list call that changes it. A retained
handler that still does one of these raises again.

Some related cases are already covered by the general rules above and are not
reported again here: a change to the identity field's *type* is a
`field_type_changed`, and an event removed from the domain outright is an
`element_removed` on that event. Deleting an event class and its `@apply`
method together is one act, so it reports once, as the removal.

That entry is safe when the event is
[deprecated past its removal version](#evolution-aware-classification). A stored
event of the deleted class still stops the rebuild with a `DeserializationError`.
Keep the class and its handler while any stream holds such an event.

### Evolution-aware classification

The checker understands three evolution mechanisms:

- **Reserved field on an event-sourced aggregate**: Removing a field from an
  event-sourced aggregate is safe when the aggregate declares the field name in
  `reserved`. The removal is also safe when the field is deprecated past its
  removal version. Without `reserved`, a kept `@apply` handler that assigns the
  removed field then raises `ValidationError` on replay.
  The `reserved` declaration does the migration: during
  replay, Protean drops an assignment to a reserved name (from a retained
  `@apply` handler for a retired event) instead of raising, so the aggregate
  still rebuilds. Protean also drops a list call that adds or removes a child:
  `append`, `extend`, `+=`, `remove`, `pop`, `clear` or `del`. The child
  entities those calls would have added are not rebuilt. Reading, comparing or
  reordering the list, as `len()`, iteration, indexing, `==` and `sort()` do,
  raises an `AttributeError` that names the field. `self.items is None` and
  `isinstance(self.items, list)` return `False`. `pop` returns `None`. Replay
  decides by the name alone, so it also drops a list call on a reserved name
  that was a plain field. Outside replay, an assignment or a list call on a
  reserved name raises, so an `@apply` handler that runs for a new event cannot
  write a removed field. The safe rating
  assumes the retained handlers only write the removed name: a handler that reads the removed collection
  still breaks replay, and a handler that builds a child entity needs that
  entity class to stay in the domain. The checker rates only the aggregate's
  own field removal safe this way, and only when the aggregate is event-sourced
  on both sides of the diff. A type change or a newly required field stays
  breaking. A stored snapshot can survive a type change and skip replay, and a
  replay raises when no event sets a required field. The checker still reports
  the [replay hazards](#replay-hazards-on-an-event-sourced-aggregate) above on
  their own. Reusing a reserved name for a live field raises at registration.
- **Deprecation grace**: A persisted element or field marked `deprecated` and removed
  at or past its `removal` version is an *expected removal*, which is safe.
  This includes internal and event-sourced events as well as published event
  contracts. On an event at the same
  `__version__`, an expected removal can still move the Protobuf numbers of the
  fields that sort after it, and the checker reports that as a breaking
  `field_number_changed`.

    The checker compares the `removal` version with the version you are releasing.
    Pass that version with `--current-version` on
    [`protean ir diff`](../cli/ir.md#protean-ir-diff) or the `protean-check-compat`
    hook. Without that version, `deprecated` does not make a removal safe. The message
    of a breaking removal then names the option when the `deprecated` block has a
    `removal` version. A `deprecated` block with no `removal` version does not make a
    removal safe at any version. `reserved` and an upcaster can each make a field
    removal safe without `deprecated`.

    A missing version segment counts as zero, so `2.3` equals `2.3.0`. The first
    segments that differ decide the order, and both must be numbers. So `v2.3` and
    `2.3rc1` do not reach the removal version `2.3`, and `v9.9` does not reach
    `v10.0`. `deprecated` then does not make the removal safe, and the message of a
    breaking removal says that the two versions cannot be compared.

    When the removal of an aggregate or a projection is expected, the checker rates
    each entity, value object, command, event and database model removed with it by
    that element's own `deprecated`. One with no `deprecated` is a breaking
    `element_removed` under its own name. To leave it out of the report, list that
    name in `exclude`. `exclude` does not clear the
    [contract breaks](#published-event-contracts) of a published event. An element
    that moves to another cluster or section is a breaking `element_removed` too. The
    generated fact event of the aggregate gets no entry. When the removal of the
    aggregate or projection is breaking, the report holds that one entry.

    A generated fact event copies the fields of the aggregate and its child
    entities. The checker rates the removal of a deprecated field on the copy by the
    `deprecated` of the original field. `reserved` covers only the aggregate's own
    field. When only `reserved` makes that removal safe, the removal on the fact
    event is breaking.

    When the old IR is [older than schema v0.5.0](#comparing-with-an-older-ir), the
    checker compares no table or stored names. The expected removal of a database
    model is then safe even when it moves the element to another table.

    Write the `removal` version as a string, such as `"0.20"`, because a number
    loses its trailing zeros. `deprecated=` refuses a number when the element or
    field is declared. The diff checks every `deprecated` block in both IR files
    before comparing them. When a hand-written file holds a malformed block, such as
    a version written as a number, the diff raises `ConfigurationError` naming the
    element or field. `protean ir diff` then prints the error on stderr and exits 2.
- **Upcaster mitigation**: When an event's `__version__` bumps and a registered
  [upcaster](../../patterns/event-versioning-and-evolution.md) chain covers the
  old→new version path, the schema-transformation changes that make up that
  bump, field removals, type changes, fields that stop accepting `None`,
  stricter field checks, added or changed validators, required-field additions,
  and the `__type__` version-string change, are downgraded from breaking to
  safe, each citing the mitigating upcaster. An added field that is safe but has
  no Avro default also cites it, and the upcaster makes adding that field
  `BACKWARD`. Two cases stay breaking: an unrelated change made in the same bump
  (for example a public→internal visibility flip), and a version bump with an
  upcaster *gap* (a prior version with no path to the new one).

---

## Breaking changes in Protean itself

See [How breaking changes are
handled](../versioning-policy.md#how-breaking-changes-are-handled) for the types
of breaking change and how each one reaches you.

---

## Deprecation lifecycle

When deprecating a domain element or field:

1. **Mark as deprecated**: declare
   `deprecated={"since": ..., "removal": ...}` on the element or field.
   `removal` is optional.
2. **Add to `exclude`** in `.protean/config.toml` if the element should
   not trigger breaking change alerts during its deprecation period. On a
   published event, `exclude` does not cover the contract breaks; see
   [Published event contracts](#published-event-contracts).
3. **Remove** in a later release, once the declared removal version has
   arrived and has been announced.
4. **Pass the version you are releasing** to the compatibility checks with
   `--current-version`, as
   [Remove a deprecated element or field](../../guides/compatibility-checking.md#remove-a-deprecated-element-or-field)
   shows. The checks then rate the removal as expected.

Events additionally accept a `superseded_by` option naming the replacement (an
Event class or a name string):

```python
--8<-- "reference/compatibility/002/domain.py:setup"
--8<-- "reference/compatibility/002/domain.py:superseded_by"
```

Protean surfaces the successor two ways. Raising a deprecated event emits a
`ProteanDeprecationWarning` (once per event type) that names the successor, and
the `DEPRECATED_ELEMENT` diagnostic appends `superseded by \`<name>\``. The
warning names an Event class by its class name (`OrderPlacedV2`). The
diagnostic names it by its fully qualified name
(`ordering.events.OrderPlacedV2` for a class defined in `ordering/events.py`).
The successor is for documentation only and is never resolved to a link, so a
name string can point to an event in another bounded context.

---

## `.protean/config.toml` reference

All settings are optional, sensible defaults apply when the file is absent.

```toml
[compatibility]
strictness = "strict"  # "strict" | "warn" | "off"
exclude = ["myapp.internal.LegacyEvent"]

[staleness]
enabled = true

[domains]
identity = "identity.domain"
catalogue = "catalogue.domain"
ordering = "ordering.domain"
```

### `[compatibility]`

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `strictness` | string | `"strict"` | `"strict"` exits non-zero on breaking changes. `"warn"` reports but allows. `"off"` skips the comparison: `ir diff` still checks its options and loads both sides, exits 2 if either step fails, then exits 0. |
| `exclude` | list of strings | `[]` | Fully-qualified names of elements to leave out of the compatibility report. A published event's contract breaks are still checked; see [Published event contracts](#published-event-contracts). |

The `protean-check-compat` pre-commit hook compares the live domain with the `ir.json`
committed at `--base`, which defaults to `HEAD`. It does not read the staged `ir.json`.
On a breaking change, the hook exits 1 under `"strict"`, and prints the change and exits
0 under `"warn"`. Under both settings, it exits 1 when a domain does not load, or when the
baseline cannot be loaded or compared. Under `"off"` it skips the comparison.

The hook takes the version you are releasing from `--current-version`, and uses it for
every domain in the `[domains]` table. That version decides the rating of a removed
deprecated element or field, as [Deprecation grace](#evolution-aware-classification)
describes. Without the option, `deprecated` does not make the removal safe.

### `[staleness]`

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `enabled` | boolean | `true` | Whether the staleness check (`protean ir check`) is active. Set to `false` to skip. |

The `protean-check-staleness` pre-commit hook reads the same key, and exits 0 when it is
`false`. The hook exits 1 in these cases:

- `ir.json` is stale or missing.
- `ir.json` has another schema version.
- The domain or the config file does not load.
- No `--domain` is given and the config file lists no domain.

With `--fix`, the hook regenerates an `ir.json` that is stale, is missing or has another
schema version, and stages it with git.

### `[domains]`

Maps logical domain names to their module paths. When present, pre-commit hooks
iterate over all configured domains automatically, no `--domain` argument
needed. Each domain's IR is stored under `.protean/<name>/ir.json`.

| Key | Type | Description |
|-----|------|-------------|
| `<name>` | string | Dotted module path to the domain (e.g. `"identity.domain"`). The key is the logical name used as the subdirectory. |
