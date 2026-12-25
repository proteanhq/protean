# Compatibility Reference

Reference documentation for Protean's IR compatibility checking system, the rules that classify changes as safe or breaking, and the deprecation lifecycle.

For the how-to guide on setting up compatibility checks, pre-commit hooks, and CI integration, see [Compatibility Checking](https://docs.proteanhq.com/dev/guides/compatibility-checking/index.md).

______________________________________________________________________

## Breaking change rules

Protean classifies changes to persisted domain elements using these rules:

| Change                                                                                                                                                                                                         | Classification                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Add optional field (or with default)                                                                                                                                                                           | Safe, unless it moves an event's Protobuf field number (see the `field_number_changed` row)                                                                                                                                                                                                                                                                                                                                                                          |
| Add required field without default                                                                                                                                                                             | **Breaking**                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| Remove field from any persisted element                                                                                                                                                                        | **Breaking**                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| Remove a field deprecated past its removal version                                                                                                                                                             | Safe (expected removal), unless it moves an event's Protobuf field number (see the `field_number_changed` row)                                                                                                                                                                                                                                                                                                                                                       |
| Remove a field from an event-sourced aggregate that declares the name `reserved`                                                                                                                               | Safe (`reserved`)                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| Rename a field of a command, an event, a value object, or an event-sourced aggregate and its entities via [`renamed_from`](https://docs.proteanhq.com/dev/reference/fields/arguments/#renamed_from), same type | Safe (`field_renamed`), unless the rename also changes the value type of a `List`, `Set` or `Dict` field or a value-object collection, changes a `Decimal` field's precision or scale in a breaking way, stops a field other than a `Reference`, or the items of a collection field, from accepting `None` with no change to its `Decimal` shape (see the rows below), or moves an event's Protobuf field number (see the `field_number_changed` row)                |
| Rename a field of a [saved element](#stored-names) and keep its stored name                                                                                                                                    | Safe (`field_renamed`)                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| Change the stored name of a saved element's field, by a rename or in its database model                                                                                                                        | **Breaking** (`stored_name_changed`)                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| Change the table name of a saved element                                                                                                                                                                       | **Breaking** (`stored_name_changed`)                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| Rename a field *and* change its type                                                                                                                                                                           | **Breaking** (`field_type_changed`)                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| Change field type                                                                                                                                                                                              | **Breaking**                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| Raise or remove a `Decimal` field's `precision`, same `scale`                                                                                                                                                  | Safe (`field_precision_widened`)                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| Lower or add a `Decimal` field's `precision`, or change its `scale`                                                                                                                                            | **Breaking** (`field_type_changed`)                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| Add a value type to a `List`, `Set` or `Dict` field                                                                                                                                                            | **Breaking** (`field_type_changed`)                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| Change the value type of a `List`, `Set` or `Dict` field or a value-object collection                                                                                                                          | **Breaking** (`field_type_changed`)                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| Remove a `List`, `Set` or `Dict` field's value type                                                                                                                                                            | **Breaking** (`field_type_changed`)                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| Make a field, or the items of a collection field, accept `None`                                                                                                                                                | Safe (`field_made_nullable`)                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| Stop a field other than a `Reference`, or the items of a collection field, from accepting `None`, with no change to its type, value type or `Decimal` shape                                                    | **Breaking** (`field_made_non_nullable`)                                                                                                                                                                                                                                                                                                                                                                                                                             |
| Remove an element                                                                                                                                                                                              | **Breaking**                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| Add a new element                                                                                                                                                                                              | Safe                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| Visibility public to internal                                                                                                                                                                                  | **Breaking**                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| Visibility internal to public                                                                                                                                                                                  | Safe                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| Change `__type__` string                                                                                                                                                                                       | **Breaking**                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| Event version bump covered by a registered upcaster                                                                                                                                                            | Safe (mitigated)                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| Turn event sourcing on or off for an aggregate                                                                                                                                                                 | **Breaking** (`event_sourcing_changed`)                                                                                                                                                                                                                                                                                                                                                                                                                              |
| Move an event-sourced aggregate's `stream_category`                                                                                                                                                            | **Breaking** (`stream_category_changed`)                                                                                                                                                                                                                                                                                                                                                                                                                             |
| Point an event-sourced aggregate's identity at another field                                                                                                                                                   | **Breaking** (`identity_field_changed`)                                                                                                                                                                                                                                                                                                                                                                                                                              |
| Drop an `@apply` handler while its event survives                                                                                                                                                              | **Breaking** (`apply_handler_removed`)                                                                                                                                                                                                                                                                                                                                                                                                                               |
| Drop a name from an event-sourced aggregate's `reserved`                                                                                                                                                       | **Breaking** (`reservation_removed`)                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| Add, remove or rename an event's field so that a field it keeps gets a different Protobuf field number, without a `__version__` bump                                                                           | **Breaking** (`field_number_changed`). Protean numbers an event's Protobuf fields in sorted name order, and the numbers must not change within one `__version__`. To fix it, bump `__version__` and register an upcaster for the old version, which may return the payload unchanged. To land the change on purpose, see [Landing a deliberate breaking change](https://docs.proteanhq.com/dev/guides/compatibility-checking/#landing-a-deliberate-breaking-change). |

Most of these rules apply to every persisted element: aggregates, entities, value objects, commands, events, database models, and projections. Some rows are the exception. The three rows on stored names and table names are checked on [saved elements](#stored-names) only. The five rows above the last one, and the `reserved` field-removal row, read attributes only an aggregate has, so they are checked on event-sourced aggregates and nowhere else. The last row, `field_number_changed`, is checked on events only, and only on an event's own fields. A field change inside a value object the event holds can move the numbers in that value object's nested message, and the check does not report it. Events the framework generates, such as fact events and process-manager transition events, are not checked, because nobody can bump their `__version__`. The check runs whether or not the project generates Protobuf schemas. A field added, removed or renamed on a command, aggregate, entity, value object or projection can still move that element's Protobuf field numbers, and the check does not report it.

### Stored names

A saved element is an aggregate, an entity of an aggregate, or a projection. An aggregate that is event-sourced in either IR, and its entities, are not saved elements. A repository reads a saved element by the stored name of each field. The stored name is the column in a table or the key in a document. It is the field's `referenced_as` when that is set, and the field's own name otherwise. A `Reference` field with no `referenced_as` is stored under the name of its link, such as `order_id` for the field `order`. An attribute of a single value object field is stored under its own `referenced_as` when that is set. It is otherwise stored under the names of the field and the attribute, such as `address_city`. A [database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/#renaming-a-stored-column) can give a field another stored name.

A field that holds child entities has no stored name. When it is annotated, such as `items: list[Item]`, a rename with `renamed_from` is a safe `field_renamed`. The IR does not record a `renamed_from` passed to `HasOne()` or `HasMany()`, so the check reports that rename as a breaking `field_removed`.

| Change to a saved element                                                                                                  | Classification                                                                                             |
| -------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------- |
| Rename `name` to `full_name`, and a database model stores `full_name` as `name`                                            | Safe (`field_renamed`)                                                                                     |
| Rename `name` to `full_name` with `renamed_from`, and no database model keeps `name`                                       | **Breaking** (`stored_name_changed`)                                                                       |
| Rename `name` to `full_name` with neither                                                                                  | **Breaking** (`field_removed`, and `required_field_added` when `full_name` is required and has no default) |
| Swap the names of `name` and `label`, with `renamed_from` on both fields, and no database model keeps the old stored names | **Breaking** (`stored_name_changed` for each field)                                                        |
| Give `name` another stored name in the database model                                                                      | **Breaking** (`stored_name_changed`)                                                                       |
| Rename an attribute, with `renamed_from`, of a value object that the element holds in a list, set or dict                  | **Breaking** (`stored_name_changed`, for the key in the stored document)                                   |
| Change `schema_name` in the database model                                                                                 | **Breaking** (`stored_name_changed`)                                                                       |

An attribute of a single value object field, such as `address.city`, has a stored name of its own. The check compares it by the same rules. An attribute renamed without `renamed_from` is also a breaking `field_removed` on the value object. When two attributes of one value object swap names, the check does not report that their stored names changed.

When a single value object field gets another value object class, the check compares the attributes of the two classes on the element. It reports a lost attribute as a breaking `field_removed`, such as `address__zip`. It rates an added attribute, or one that changes its type, as it rates a field. A renamed field that loses an attribute this way gets no safe `field_renamed`.

When a list, set or dict of value objects gets a class with another class name, the check reports a breaking `field_type_changed` for the field. The check compares only the class name there. So it reports no `field_type_changed` when the new class has the same name and comes from another module.

Two fields can swap names, each with the other's name in `renamed_from`. Three or more fields can swap in a circle. When at least one of those `renamed_from` names is new since the old IR, the check also compares each old field with the field that now names it. When both IRs declare all of them, the check compares each field only with the old field of the same name. So when two fields swap back and add no `renamed_from`, it reports a `stored_name_changed` only for a name that a database model now stores under another name.

When `name` is a `String` and `label` is an `Integer` on both sides, a swap that adds a `renamed_from` reports a breaking `field_type_changed` for each field, even when a database model keeps both stored names. Outside a swap, a field that is still in the element keeps its own data. The check then ignores its name in another field's `renamed_from`.

The check compares each database model of the element separately. When one model keeps the stored name and another changes it, the report holds a safe `field_renamed` entry and a breaking `stored_name_changed` entry that names the second model. The check compares a database model that only one IR holds with the default stored names of the fields in the other IR. A default stored name is the name a field has with no `referenced_as` and no database model.

The IR records a field's `referenced_as` in the `stored_names` map of a database model. On an element with no database model, the check does not see `referenced_as` and compares the names that the fields have without it. So it does not report a `referenced_as` that you add, change or remove there.

Protean adds a `Reference` field to a child entity for its parent. The link of that field is stored under one of these names, unless a database model renames it:

- With `items = HasMany(Item)`, the name is `<parent>_<identifier>`, such as `order_code`. A `via` does not change it.
- With `items: list[Item]` as the only field that holds the child, the name is the field's `via`. With no `via`, it is `<parent>_id`, such as `order_id`.

The check reads the name only from a database model of the child. When neither IR has a database model for the child, the check reports no change to the link. The IR also records a `via` on the parent's field, and `ir diff` lists a changed `via` as a changed attribute that is neither safe nor breaking. When only one IR has a model, the check compares it with the name `<parent>_<identifier>`. It can then report a break although the column stays the same.

A new stored name does not change an Avro schema, which holds the field's own name. So `stored_name_changed` lowers the Avro verdict only when the field is also renamed. The verdict then follows the rename. When fields swap names, `stored_name_changed` does not lower the verdict.

### Fields that accept `None`

The check compares whether a field accepts `None`, and whether the items of a collection field accept `None`. The IR does not record whether a `Reference` field accepts `None`, so the check reports no `None` change for it.

| From                | To                  | Classification      |
| ------------------- | ------------------- | ------------------- |
| `note: str`         | \`note: str         | None = None\`       |
| \`note: str         | None = None\`       | `note: str`         |
| `scores: list[int]` | \`scores: list\[int | None\]\`            |
| \`scores: list\[int | None\]\`            | `scores: list[int]` |

When the same field also changes its type, its value type or its `Decimal` shape, the check reports that change alone. So a `Decimal` field that gains precision and stops accepting `None` gets only the safe `field_precision_widened`, although a stored `None` no longer loads. The Avro verdict is `BACKWARD` for `field_made_nullable` and `FORWARD` for `field_made_non_nullable`.

### Fields that use a shared type

The check compares a field that names a [shared type](https://docs.proteanhq.com/dev/reference/ir-specification/#shared-types) in `shared_type` by the type and options that the shared type and the field give together. So a move between a bare type and a shared type with the same type and options is not breaking. For example, take `type OrderId = Annotated[str, field(max_length=8)]`. The check reports nothing when `order_id: str = field(max_length=8)` becomes `order_id: OrderId`. `protean ir diff` still lists the new `shared_type` of `order_id`, and lists `OrderId` under `Shared Types`.

A change inside a shared type is classified on each field that takes the changed key from it. When `OrderId` changes from `str` to `int`, an `order_id: OrderId` field of kind `standard` reports a breaking `field_type_changed`. A field of kind `auto`, such as `order_id: OrderId = auto(identifier=True)`, keeps the type `Auto` and reports no type change.

The check does not compare the options of a collection's item type. When `CustomerId` gets a longer `max_length`, a `customer_ids: list[CustomerId]` field reports no change. `protean ir diff` still lists `CustomerId` under `Shared Types`.

### Comparing with an older IR

An IR before schema v0.5.0 holds no stored names and does not record whether a field accepts `None`. When only the left IR is older than v0.5.0, the check applies these rules:

- The types `Text` and `Status` compare as `String`.
- The type `Identifier` compares as `String`. On an identifier field, it compares as the type that the domain's `identity_type` gives.
- A field accepts `None` in the older IR when it is optional and has no default. An identifier, a `HasMany` field and a `Reference` field never do. The check compares the result with the newer IR.
- The older IR records `note: str` and `note: str | None` with no default the same way, as `required`. The check reads both as refusing `None`. So an unchanged `note: str | None` reports a safe `field_made_nullable`.
- The older IR does not show whether these accept `None`: a field with a default, a list of value objects that it does not mark as `required`, and the items of every collection. The check reports no `None` change for them.
- The check compares no stored names and no table names. A rename with `renamed_from` follows the rule for a command or an event on every element.

When the right IR is older than v0.5.0, the check compares no stored names, no table names and no `None` changes.

### Decimal precision and scale

A `Decimal` field that stays `Decimal` is compared on its `precision` and `scale`. A change from another type to `Decimal`, or back, is an ordinary `field_type_changed`.

| From                             | To                               | Classification                      |
| -------------------------------- | -------------------------------- | ----------------------------------- |
| `Decimal(precision=10, scale=2)` | `Decimal(precision=19, scale=2)` | Safe (`field_precision_widened`)    |
| `Decimal(precision=10, scale=2)` | `Decimal(scale=2)`               | Safe (`field_precision_widened`)    |
| `Decimal(precision=19, scale=2)` | `Decimal(precision=10, scale=2)` | **Breaking** (`field_type_changed`) |
| `Decimal(scale=2)`               | `Decimal(precision=19, scale=2)` | **Breaking** (`field_type_changed`) |
| `Decimal(precision=19, scale=2)` | `Decimal(precision=19, scale=4)` | **Breaking** (`field_type_changed`) |

Widening is safe because every old value still fits, both in a JSON payload and in a wider `NUMERIC(p, s)` column. The same rules apply to a field renamed with `renamed_from`. A widening rename reports `field_precision_widened` beside the entry for the rename. Any other shape change reports `field_type_changed`. On a [saved element](#stored-names), the report also holds the entry for the rename, which is `field_renamed` or `stored_name_changed`. On any other element, `field_type_changed` replaces `field_renamed`.

The Avro verdict for `field_precision_widened` is `NONE`, even though the report calls it safe. Avro matches two `decimal` types only when precision and scale are both equal. A change of visibility from public to internal also gives two different verdicts: the report calls it breaking, and the Avro verdict is `FULL`.

### Dict and List value types

A `List`, `Set` or `Dict` field that keeps its collection type is compared on its value type, which the IR records as `content_type`. A collection of value objects is compared the same way. The check reports a breaking change when that name differs. Adding or changing a value type means rows stored before the change can fail to load. Removing one means a reader still on the old code can reject rows written after it. Either way, old and new code no longer accept the same rows.

| From                                      | To                                        | Classification                      |
| ----------------------------------------- | ----------------------------------------- | ----------------------------------- |
| `Dict()`                                  | `Dict(value_type=ValueObject(TierPrice))` | **Breaking** (`field_type_changed`) |
| `Dict(value_type=ValueObject(TierPrice))` | `Dict(value_type=ValueObject(Band))`      | **Breaking** (`field_type_changed`) |
| `Dict(value_type=ValueObject(TierPrice))` | `Dict()`                                  | **Breaking** (`field_type_changed`) |
| `List(content_type=String)`               | `List(content_type=Integer)`              | **Breaking** (`field_type_changed`) |

The message names both value types: "Field 'tier_prices' value type changed from 'unset' to 'TierPrice'". An untyped `Dict()` records no value type and shows as `unset`. An untyped `List()` records `Any` and shows as `Any`. When a field renamed with `renamed_from` also changes its value type, the check reports `field_type_changed`. On a [saved element](#stored-names), the report also holds the entry for the rename. On any other element, `field_type_changed` replaces `field_renamed`.

The check compares only the value type's name, so a change that keeps the name is not reported. These changes give no entry:

- A value object swapped for another value object with the same class name from a different module.
- A change inside a nested value type that keeps its outer name, such as `list[list[int]]` to `list[list[str]]` or `list[dict[str, int]]` to `list[dict[str, str]]`.
- A change between two `choices` lists of one value type. The IR records the value type, such as `String`.

### Published event contracts

`diff_ir()` also checks every published event in its `contracts` section and lists the breaks in `contracts.breaking_changes`. `diff_ir()` sets `summary.has_breaking_changes` from that list. The published-contract check applies the same field rules as the compatibility report: a field type change, a collection value type change, a breaking `Decimal` precision or scale change, a field or item that [stops accepting `None`](#fields-that-accept-none), and a required field added without a default. So for a published event's fields, the two lists flag the same field breaks, with these exceptions:

- An event version bump covered by an upcaster: the report marks those field changes as mitigated, and the contract check does not.
- An event that becomes published in the same diff: the contract check compares only events published on both sides, so a field break in that diff is in the report alone.
- A field inside a value object the event holds: the report flags it on the value object, and the contract check compares only the event's own fields.
- `exclude` in `.protean/config.toml` filters the compatibility report only. A contract break on an excluded published event still counts as breaking. `protean ir diff` and the `protean-check-compat` hook still print it.
- A change that moves an event's Protobuf field number within one `__version__`: the report flags it as `field_number_changed` for every event you define and do not list in `exclude`, published or not, and the contract check has no matching entry.

The contract check writes these field entries. In the table, the List column names the key under `contracts` that holds each entry:

| Entry `type`                       | List                | When                                                                                                                                                                                                                                                                                                  | Keys                                                                                        |
| ---------------------------------- | ------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------- |
| `contract_field_type_changed`      | `breaking_changes`  | A field's type changes, a collection field's value type changes, or a `Decimal` field's shape changes in a breaking way. A field renamed with `renamed_from` carries `renamed_to`; a field that keeps its name does not.                                                                              | `fqn`, `field`, `left`, `right`, `message`, and `renamed_to` on a rename                    |
| `contract_field_made_non_nullable` | `breaking_changes`  | A field, or the items of a collection field, stops accepting `None`, and the type, value type and `Decimal` shape stay the same. A field renamed with `renamed_from` carries `renamed_to`.                                                                                                            | `fqn`, `field`, `left`, `right`, `message`, and `renamed_to` on a rename                    |
| `contract_required_field_added`    | `breaking_changes`  | A required field without a default is added                                                                                                                                                                                                                                                           | `fqn`, `field`, `message`                                                                   |
| `contract_field_removed`           | `breaking_changes`  | A field is removed, no rename claims it, and the next row does not apply                                                                                                                                                                                                                              | `fqn`, `field`, `classification`, `message`, and `deprecated` when the field was deprecated |
| `contract_field_removed`           | `expected_removals` | A deprecated field is removed at or after its removal version, and the caller passed `current_version` to `diff_ir()`. This is not a break. `protean ir diff` and the `protean-check-compat` hook do not pass `current_version`, so there the removal is a `premature_removal` in `breaking_changes`. | `fqn`, `field`, `classification` (always `expected_removal`), `deprecated`, `message`       |
| `contract_field_renamed`           | `renamed_fields`    | A field is renamed with `renamed_from`, and the rename gives neither `contract_field_type_changed` nor `contract_field_made_non_nullable`. This is not a break.                                                                                                                                       | `fqn`, `field`, `renamed_to`, `message`                                                     |

`protean ir diff` prints the report's breaking changes and `contracts.breaking_changes` under "Breaking Changes". When the report and `contracts.breaking_changes` hold the same break (the same event, the same field, and the same kind of change), `protean ir diff` prints it once, with the contract message.

### Replay hazards on an event-sourced aggregate

An event-sourced aggregate's authoritative state is a stream of events, rebuilt by reading that stream and applying the events in it. A snapshot is a rebuildable cache beside the stream, as [Snapshots and schema changes](https://docs.proteanhq.com/dev/guides/change-state/snapshots/#snapshots-and-schema-changes) describes. So the checker reports the changes that stop Protean from rebuilding the aggregate from its stream, even when the aggregate's fields stay the same.

The stream an aggregate reads is named `f"{stream_category}-{identifier}"`, so moving the stream category leaves the whole history under the old name. For the same reason, pointing the identity at another field makes the aggregate read a stream keyed by a value no writer ever used. Either way a load of an existing aggregate finds nothing. Turning event sourcing on or off changes where state lives, and the old state cannot be read the new way. Dropping an `@apply` handler while its event survives leaves historical events of that type with nothing to apply them, and the rebuild raises. Dropping a name from `reserved` makes the earlier removal of that field breaking again. Replay then stops dropping an assignment to the name, a call to its `add_<name>` or `remove_<name>` helper, and a list call that changes it. A retained handler that still does one of these raises again.

Some related cases are already covered by the general rules above and are not reported again here: a change to the identity field's *type* is a `field_type_changed`, and an event removed from the domain outright is an `element_removed` on that event. Deleting an event class and its `@apply` method together is one act, so it reports once, as the removal.

### Evolution-aware classification

The checker understands three evolution mechanisms:

- **Reserved field on an event-sourced aggregate**: Removing a field from an event-sourced aggregate is safe only when the aggregate declares the field name in `reserved`. The `reserved` declaration does the migration: during replay, Protean drops an assignment to a reserved name (from a retained `@apply` handler for a retired event) instead of raising, so the aggregate still rebuilds. Protean also drops a call to the `add_<name>` or `remove_<name>` helper of a removed association, and a list call that changes it: `append`, `extend`, `+=`, `remove`, `pop`, `clear` or `del`. The child entities those calls would have added are not rebuilt. `get_one_from_<name>` and `filter_<name>` still raise. The safe rating assumes the retained handlers only write the removed name: a handler that reads the removed collection still breaks replay, and a handler that builds a child entity needs that entity class to stay in the domain. The checker rates only the aggregate's own field removal safe this way, and only when the aggregate is event-sourced on both sides of the diff. A type change or a newly required field stays breaking, because a stored snapshot can survive a type change and skip replay, and replay runs no required-field check. The checker still reports the [replay hazards](#replay-hazards-on-an-event-sourced-aggregate) above on their own. Reusing a reserved name for a live field raises at registration.
- **Deprecation grace**: A field marked `deprecated` and removed at or past its `removal` version is an *expected removal* (safe), not a breaking one. This applies to every persisted element, including internal and event-sourced events (not only published event contracts). On an event at the same `__version__`, an expected removal can still move the Protobuf numbers of the fields that sort after it, and the checker reports that as a breaking `field_number_changed`. The checker compares the `removal` version against the release version. The `protean ir diff` CLI does not yet supply a release version, so this downgrade applies when the diff is run with an explicit current version. Write the `removal` version as a string, such as `"0.20"`, because a number loses its trailing zeros. `deprecated=` refuses a number when the element or field is declared. The diff checks every `deprecated` block in both IR files before comparing them. When a hand-written file holds a malformed block, such as a version written as a number, the diff raises `ConfigurationError` naming the element or field. `protean ir diff` then prints the error on stderr and exits 2.
- **Upcaster mitigation**: When an event's `__version__` bumps and a registered [upcaster](https://docs.proteanhq.com/dev/patterns/event-versioning-and-evolution/index.md) chain covers the old→new version path, the schema-transformation changes that make up that bump, field removals, type changes, fields that stop accepting `None`, required-field additions, and the `__type__` version-string change, are downgraded from breaking to safe, each citing the mitigating upcaster. Two cases stay breaking: an unrelated change made in the same bump (for example a public→internal visibility flip), and a version bump with an upcaster *gap* (a prior version with no path to the new one).

______________________________________________________________________

## Breaking changes in Protean itself

See [How breaking changes are handled](https://docs.proteanhq.com/dev/reference/versioning-policy/#how-breaking-changes-are-handled) for the types of breaking change and how each one reaches you.

______________________________________________________________________

## Deprecation lifecycle

When deprecating a domain element or field:

1. **Mark as deprecated**: declare `deprecated={"since": ..., "removal": ...}` on the element or field. `removal` is optional.
1. **Add to `exclude`** in `.protean/config.toml` if the element should not trigger breaking change alerts during its deprecation period. On a published event, `exclude` does not cover the contract breaks; see [Published event contracts](#published-event-contracts).
1. **Remove** in a later release, once the declared removal version has arrived and has been announced.

The `protean ir diff` command distinguishes expected removals (deprecated elements past their removal version) from unexpected removals.

Events additionally accept a `superseded_by` option naming the replacement (an Event class or a name string):

```
from protean import Aggregate, Domain, Event
from protean.fields import Identifier

domain = Domain(name="Ordering")


class Order(Aggregate):
    customer_id: Identifier(required=True)


class OrderPlacedV2(Event, part_of=Order):
    order_id: Identifier(required=True)


class OrderPlaced(
    Event,
    part_of=Order,
    deprecated={"since": "0.16", "removal": "0.19"},
    superseded_by=OrderPlacedV2,
): ...
```

Protean surfaces the successor two ways. Raising a deprecated event emits a `ProteanDeprecationWarning` (once per event type) that names the successor, and the `DEPRECATED_ELEMENT` diagnostic appends ```` superseded by \```. The warning names an Event class by its class name ( ````OrderPlacedV2`). The diagnostic names it by its fully qualified name (`ordering.events.OrderPlacedV2`for a class defined in`ordering/events.py\`). The successor is for documentation only and is never resolved to a link, so a name string can point to an event in another bounded context.

______________________________________________________________________

## `.protean/config.toml` reference

All settings are optional, sensible defaults apply when the file is absent.

```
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

| Key          | Type            | Default    | Description                                                                                                                                                                                                    |
| ------------ | --------------- | ---------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `strictness` | string          | `"strict"` | `"strict"` exits non-zero on breaking changes. `"warn"` reports but allows. `"off"` skips the comparison: `ir diff` still checks its options and loads both sides, exits 2 if either step fails, then exits 0. |
| `exclude`    | list of strings | `[]`       | Fully-qualified names of elements to leave out of the compatibility report. A published event's contract breaks are still checked; see [Published event contracts](#published-event-contracts).                |

### `[staleness]`

| Key       | Type    | Default | Description                                                                         |
| --------- | ------- | ------- | ----------------------------------------------------------------------------------- |
| `enabled` | boolean | `true`  | Whether the staleness check (`protean ir check`) is active. Set to `false` to skip. |

### `[domains]`

Maps logical domain names to their module paths. When present, pre-commit hooks iterate over all configured domains automatically, no `--domain` argument needed. Each domain's IR is stored under `.protean/<name>/ir.json`.

| Key      | Type   | Description                                                                                                        |
| -------- | ------ | ------------------------------------------------------------------------------------------------------------------ |
| `<name>` | string | Dotted module path to the domain (e.g. `"identity.domain"`). The key is the logical name used as the subdirectory. |
