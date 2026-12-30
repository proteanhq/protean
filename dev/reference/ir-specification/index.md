# IR Specification

The Intermediate Representation (IR) is the JSON document that Protean builds from an initialized `Domain`. Each document validates against a published [JSON Schema](#json-schema).

For the reasons behind the format, see [Intermediate Representation](https://docs.proteanhq.com/dev/concepts/internals/ir/index.md). To generate an IR document, see [Inspecting the IR](https://docs.proteanhq.com/dev/guides/compose-a-domain/inspecting-the-ir/index.md).

______________________________________________________________________

## Compatibility Contract

### Versioning

The `ir_version` field uses semantic versioning (`MAJOR.MINOR.PATCH`):

- **Patch** (0.1.0 → 0.1.1): Bug fixes in IR generation. No schema changes.
- **Minor** (0.1.0 → 0.2.0): Additive changes only. New optional keys, new sections, new element types, new field `type` values. **Consumers of 0.1.0 can read 0.2.0 by ignoring unknown keys and handling unknown `type` values.** A field with a shared type leaves out `type`, `target` and the other keys the type supplies, so read it as [Resolving a field](#resolving-a-field) describes.
- **Major** (0.x → 1.0): Breaking changes. Keys may be removed, renamed, or change meaning.

### Consumer Rules

1. **MUST ignore unknown keys** at every level.
1. **MUST NOT rely on key ordering** for semantics.
1. **SHOULD provide defaults** for missing optional keys.
1. **MUST check `ir_version`** and reject documents with a higher major version.
1. **SHOULD treat an unknown field `type`** as an opaque value, not as an error. For example, v0.3.0 added `Decimal`, which a v0.2.0 schema rejects.

### Producer Rules

1. **MUST NOT remove or rename** existing keys in minor versions.
1. **MAY add new keys**, top-level sections, element type values, or field `type` values in minor versions.
1. **MUST include `ir_version`** in every document.
1. **MUST bump the schema version on any structural change**: Any change to the JSON Schema (a new key, section, or element type) bumps the IR schema minor version. The `ir_version` a document carries is the version it was built against.
1. **MUST keep the published schema byte-identical to the runtime schema**: The runtime schema at `src/protean/ir/schema/vX/schema.json` is authoritative; `IRBuilder` emits against it and examples validate against it. The published copy at `docs/assets/ir/vX/schema.json` MUST be a byte-for-byte copy. A test (`tests/ir/test_schema_publication.py`) enforces this in CI, so re-publish the docs copy in the same change that edits the runtime schema.

IR schema 1.0

The IR schema stays at `0.x` while the framework is pre-1.0. IR schema **1.0 is cut alongside framework 1.0**, in a separate release-time change, once the structure is frozen.

### Version discipline in tooling

`protean ir check` compares the stored baseline's `ir_version` against the current schema version before comparing checksums. `protean ir check` reports a baseline built against a different schema version as a **version mismatch** (exit code 3). A version mismatch is distinct from stale content (exit code 1), because checksums are not comparable across schema versions. Regenerate the baseline against the current schema to clear it.

______________________________________________________________________

## Top-Level Structure

```
{
  "$schema": "https://docs.proteanhq.com/assets/ir/v0.5.0/schema.json",
  "ir_version": "0.5.0",
  "generated_at": "2026-03-01T12:00:00Z",
  "checksum": "sha256:a1b2c3...",

  "domain": { },
  "contracts": { },
  "clusters": { },
  "projections": { },
  "flows": { },
  "elements": { },
  "diagnostics": [ ]
}
```

| Section         | Purpose                                                         | Maps to                                                                           |
| --------------- | --------------------------------------------------------------- | --------------------------------------------------------------------------------- |
| `domain`        | Bounded context identity and global config                      | `Domain.__init__()` and `Config2`                                                 |
| `clusters`      | Aggregate clusters: elements within each aggregate boundary     | `_assign_aggregate_clusters()` output                                             |
| `projections`   | Read side (CQRS): projections, projectors, queries              | Cross-aggregate, not tied to one cluster                                          |
| `flows`         | Cross-aggregate coordination: domain services, PMs, subscribers | Elements spanning 2+ aggregates                                                   |
| `contracts`     | Published language: events available to other BCs               | Derived from `published` annotations                                              |
| `elements`      | Flat index by element type for O(1) lookup                      | Derived from all sections                                                         |
| `diagnostics`   | Builder warnings and errors                                     | Informational, IR is valid regardless                                             |
| `enrichers`     | Registered aggregate, command and event enrichers               | `Domain.register_*_enricher()`                                                    |
| `upcasters`     | Registered upcaster edges, by event class name                  | the `Upcaster` class statement                                                    |
| `shared_types`  | Field types that a `type` statement names, each listed once     | The `type` statements that the fields in the IR record                            |
| `value_objects` | Value objects that no cluster places                            | Registered value objects outside every cluster, except abstract and internal ones |

### Top-Level Metadata

| Field           | Type   | Required | Description                                                                         |
| --------------- | ------ | -------- | ----------------------------------------------------------------------------------- |
| `$schema`       | string | yes      | URI to the IR JSON Schema                                                           |
| `ir_version`    | string | yes      | Semantic version of the IR format                                                   |
| `generated_at`  | string | no       | ISO 8601 UTC timestamp. `protean ir show --canonical` omits it                      |
| `checksum`      | string | yes      | `sha256:` prefixed hex digest                                                       |
| `contracts`     | object | no       | Omitted when no published events                                                    |
| `enrichers`     | object | no       | Omitted when the domain registers no enrichers                                      |
| `upcasters`     | object | no       | Omitted when the domain registers no upcasters                                      |
| `shared_types`  | object | no       | Omitted when no field records a `shared_type` or a `content_shared_type`            |
| `value_objects` | object | no       | Omitted when every value object that is neither abstract nor internal has a cluster |
| `diagnostics`   | list   | yes      | May be empty `[]`                                                                   |

### Checksum Algorithm

1. Build the complete IR dict
1. Remove the `$schema`, `ir_version`, `generated_at`, `checksum` and `elements` keys
1. Remove the `teaching_skills` key from each entry in `diagnostics`
1. Serialize to **canonical JSON**: sorted keys, no indent, separators `(',', ':')` (compact, no whitespace)
1. Encode to UTF-8 bytes
1. Compute SHA-256
1. Format as `"sha256:<hex_digest>"`

______________________________________________________________________

## Domain Metadata

The `domain` section captures bounded context identity and global configuration.

```
{
  "domain": {
    "name": "Ordering",
    "normalized_name": "ordering",
    "camel_case_name": "Ordering",
    "identity_strategy": "uuid",
    "identity_type": "string",
    "event_processing": "async",
    "command_processing": "async"
  }
}
```

| Field                | Source                   | Description                             |
| -------------------- | ------------------------ | --------------------------------------- |
| `name`               | `domain.name`            | Display name                            |
| `normalized_name`    | `domain.normalized_name` | Lowercase form for stream prefixes      |
| `camel_case_name`    | `domain.camel_case_name` | CamelCase form for `__type__` strings   |
| `identity_strategy`  | Config                   | `"uuid"`, `"function"`, or `"database"` |
| `identity_type`      | Config                   | `"string"`, `"integer"`, or `"uuid"`    |
| `event_processing`   | Config                   | `"sync"` or `"async"`                   |
| `command_processing` | Config                   | `"sync"` or `"async"`                   |

Database connection strings, broker URLs, and other deployment-specific settings are excluded. The IR captures structural identity, not deployment topology.

______________________________________________________________________

## Aggregate Clusters

The `clusters` section is the heart of the IR. Each key is an aggregate's FQN, and the value contains the complete cluster.

### Cluster Structure

```
{
  "clusters": {
    "<aggregate_fqn>": {
      "aggregate": { },
      "entities": { },
      "value_objects": { },
      "commands": { },
      "events": { },
      "command_handlers": { },
      "event_handlers": { },
      "application_services": { },
      "repositories": { },
      "database_models": { }
    }
  }
}
```

An element belongs to a cluster when its `meta_.aggregate_cluster` points to the cluster's root aggregate. Empty sub-sections are included with `{}` to make the structure predictable.

### Common Element Shape

Every element carries a consistent set of base attributes:

```
{
  "fqn": "ecommerce.ordering.Order",
  "name": "Order",
  "module": "ecommerce.ordering",
  "element_type": "AGGREGATE",
  "description": "Root aggregate for customer orders.",
  "auto_generated": false
}
```

| Attribute        | Type   | Required | Description                                                                                       |
| ---------------- | ------ | -------- | ------------------------------------------------------------------------------------------------- |
| `fqn`            | string | yes      | Fully qualified name, the stable identifier                                                       |
| `name`           | string | yes      | Short class name                                                                                  |
| `module`         | string | yes      | Python module path                                                                                |
| `element_type`   | string | yes      | `DomainObjects` enum value                                                                        |
| `description`    | string | no       | From class docstring. Omitted if none                                                             |
| `auto_generated` | bool   | no       | `true` for framework-generated elements. Omitted (defaults to `false`) for user-declared elements |

### Aggregate

The aggregate element includes options, identity, fields, invariants, and (for event-sourced aggregates) apply handlers.

**Options reference:**

| Option              | Type            | Default                                       | Description                                                                                                         |
| ------------------- | --------------- | --------------------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| `is_event_sourced`  | bool            | `false`                                       | Uses event sourcing                                                                                                 |
| `fact_events`       | bool            | `false`                                       | Auto-generate fact events on persistence                                                                            |
| `provider`          | string          | `"default"`                                   | Database provider name                                                                                              |
| `schema_name`       | string          | underscore(class_name)                        | Derived table/collection name. A database model's `schema_name` overrides it in storage                             |
| `stream_category`   | string          | `{normalized_name}::{underscore(class_name)}` | Event stream prefix                                                                                                 |
| `auto_add_id_field` | bool            | `true`                                        | Auto-inject an `id` field                                                                                           |
| `limit`             | int             | `100`                                         | Default query result limit                                                                                          |
| `reserved`          | array of string | omitted                                       | Field names that once existed and can never be declared again, sorted. Present only when the aggregate declares one |

**Invariants** are grouped by stage, always fully present. Each stage lists one entry per invariant method, sorted by name:

```
"invariants": {
  "pre": [
    {"name": "validate_order_not_cancelled", "hash": "sha256:<hex digest>"}
  ],
  "post": [
    {"name": "total_must_be_positive", "hash": "sha256:<hex digest>"}
  ]
}
```

`name` is the method name. `hash` is the [source hash](#source-hash) of the method, decorator included, so a change to `@invariant.post(code=...)` changes it. An entry has no `hash` when Python cannot return the method's source. Before v0.5.0, each stage listed the method names as strings. `protean ir diff` reads both forms. It lists an invariant whose hash differs under `changed`, with the left and right hashes. When only one side carries a hash, it reports no change.

#### Source hash

The source hash is `sha256:` followed by the hex SHA-256 digest of the callable's source, parsed with `ast.parse` and written back with `ast.unparse`, with each docstring removed. A change to comments, blank lines, line breaks, indentation, quote style or a docstring keeps the hash. A change to a name, a constant or an operator changes it. A lambda hashes its own expression, so two lambdas on one line get different hashes, and a change to another argument on the same line keeps each hash. A `functools.partial` hashes the function it wraps. A validator object hashes the source of its class and of each base class outside the standard library, so an edit to an inherited `__call__` changes the hash. A bound method, such as `checker.check`, hashes the method alone.

**Apply handlers** (event-sourced only) map event FQN to method name:

```
"apply_handlers": {
  "banking.accounts.AccountOpened": "on_account_opened",
  "banking.accounts.DepositMade": "on_deposit_made"
}
```

### Entity

Entities carry `part_of` (FQN of parent aggregate or entity), their own `identity_field`, `fields`, `invariants`, and `options`. The link that Protean adds to the parent appears as a regular field with `"kind": "reference"`.

### Value Object

Value objects carry `part_of` (may be `null` for standalone VOs), `fields`, and `invariants`. They cannot have an `identifier` or a `unique` field, and they hold no entity.

### Command

Commands carry `__type__` (message routing string: `{Domain}.{ClassName}.{version}`), `__version__`, `part_of`, and `fields`. Commands are immutable data, no invariants, no identity field. Commands are always internal to the bounded context.

### Event

Events additionally carry `is_fact_event` and `published` flags:

- `is_fact_event`: `true` for auto-generated fact events
- `published`: `true` if part of the BC's published language (defaults to `false`, omitted per sparse representation)

When an aggregate has `fact_events: true`, the framework auto-generates a fact event class that appears in the cluster's `events` section with both `is_fact_event: true` and `auto_generated: true`.

### Command Handler

Command handlers include a `handlers` map (`__type__` → list of method names), `stream_category`, and a `subscription` block.

`sequential_by` appears when the handler was registered with that option. It is a non-empty string: the name of the message field used as the partition key. The key is absent when the option is unset. What the key does at runtime depends on the handler kind and the broker; see [`sequential_by`](https://docs.proteanhq.com/dev/reference/server/sequential-by/index.md).

### Event Handler

Event handlers include a `handlers` map, an optional `source_stream` for origin filtering, `stream_category`, and a `subscription` block. The `$any` wildcard key means the handler processes all events on its stream.

Event handlers carry an optional `sequential_by` too, with the same meaning and type as on command handlers.

### Other Cluster Elements

`application_services`, `repositories`, and `database_models` carry base attributes plus `part_of`. Database models additionally carry `element`. They carry `database` and `schema_name` only when the model sets them. `element` is the FQN of the aggregate or entity that the model stores, and `part_of` is the FQN of the cluster's aggregate. A database model that declares `Index.from_sql` entries carries an `indexes` list. Each entry holds `raw: true`, `dialect` and `ddl`, and `name` when the declaration gives one. The aggregate, entity and projection entries list only portable indexes.

A database model whose stored names differ from the defaults carries a `stored_names` map. Each key is a domain name, such as `name` or `address__street`, and each value is the stored name. The map holds only the names that differ from the defaults, sorted by key, such as `{"name": "full_name"}`. A rename in the model gives such a name. The key is absent when no stored name differs.

The key and the default name of the link to a parent depend on the parent's field that holds the child. The child's generated `reference` entry has a `links` map, which lists each key with the attribute that holds the link ([Field attributes](#field-attributes)). For an `Order` with the identifier `order_code`:

| Field of `Order`                              | Key                | Default name       |
| --------------------------------------------- | ------------------ | ------------------ |
| `items: list[Item]`                           | `order_id`         | `order_id`         |
| `items: list[Item] = field(via="parent_ref")` | `order_order_code` | `order_order_code` |

The second field stores the link as `parent_ref`, so the model of `Item` records `{"order_order_code": "parent_ref"}`. When several fields hold one child through separate links, the key and the default name of each link are its own name.

### Method Edges

Elements that own methods can carry a `method_edges` map (added in v0.2.0), keyed by method name. It records two behavioral edges the builder derives by reading method bodies:

```
"method_edges": {
  "place_order": { "raises": ["ecommerce.ordering.OrderPlaced"] },
  "handle_place_order": {
    "invokes": [{ "element": "ecommerce.ordering.Order", "method": "place_order" }]
  }
}
```

- **`raises`** (aggregates and entities) lists the FQNs of events a method raises. It is derived by co-location: every registered event constructed in a method that also calls `raise_`. It can over-report (a method that builds two events and raises one records both) and under-report (an event built in a helper and raised through it is missed).

- **`invokes`** (command handlers, event handlers, projectors, process managers) lists the element methods a handler method calls, each an `{element, method}` pair. It is derived by matching a call's method name against the methods in scope (the handler's cluster, or for a process manager or projector the union of the clusters its handled messages reach). The match is receiver-blind: a name that matches more than one method in scope is skipped (so an edge can be missing), and a unique name is recorded even when the real receiver is something else (so an edge can be wrong). A projector or process manager is scoped to aggregate and entity method names, so it rarely carries a real edge. The calls of a handler method include those it reaches, at any depth, through a function defined at the top level of the same module and through a private method of the handler class called on `self`. The receiver is the method's first parameter, whatever its name, and a class method's `cls` counts. The builder visits each function once per handler, so a cycle of helpers ends. The edge is recorded under the calling handler method, and the private method keeps its own key with its own edges. When a module defines a function twice, the builder follows the last definition. A private method that the class defines twice is not followed, because its own key reports the first definition. The builder reads each helper as written, so it follows a decorated helper even when the decorator returns another callable. A `global` declaration alone does not stop a call from being followed. A `staticmethod` bound to another name is not recognised, so the builder follows a call on that method's first parameter. The builder does not follow:

  - a helper imported from another module
  - a call to a name the calling function binds itself, for example as a parameter or a local variable
  - a helper defined under a module-level `if` or `try`
  - a helper name that another binding in the module rebinds, including a walrus in a decorator or default and an assignment under a `global` declaration
  - any helper in a module with a `*` import
  - a module-level helper called from a handler class defined inside a function
  - an inherited private method
  - a private-method call from a `staticmethod`
  - a call inside a lambda
  - a helper wrapped in `functools.partial` or passed as a value
  - a call on a receiver other than the method's first parameter

Both edges are read from the source as written, so they are a guide rather than a proven fact. The map is sparse: a method with no edge is absent, an element with no edged method carries no `method_edges` key, and only the non-empty side of an edge appears.

______________________________________________________________________

## Field Representation

Fields use a uniform schema with `kind` as the discriminator. Three design rules govern field representation:

1. **Flat structure**: All attributes are top-level keys. No nesting.
1. **Sparse representation**: Only non-default, meaningful attributes are present. A field without `max_length` does not include `"max_length": null`.
1. **Extensible**: Future field attributes can be added in minor versions.

### Field Kinds

| `kind`                | Source                                                                                                                                                                                                                                                                            | Description                                                                                                                                                                                                                                                           |
| --------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `"standard"`          | A field that holds a plain value or a collection of plain values. Its annotation is a type such as `str` or `uuid.UUID`, a collection such as `set[str]` or `list[float]`, an `Enum`, or a [custom class](https://docs.proteanhq.com/dev/reference/fields/custom-fields/index.md) | Data field. `type` names the value type. A field leaves `type` out when its [shared type](#shared-types) supplies it                                                                                                                                                  |
| `"auto"`              | `auto()`, or the `id` that Protean adds                                                                                                                                                                                                                                           | Generated value. `type` names the type of that value: `String`, `Integer` or `UUID` (`Auto` before v0.5.0). A fact event's copy of the field has the kind `standard` and the same `type`. A field leaves `type` out when its [shared type](#shared-types) supplies it |
| `"value_object"`      | A `SomeVO` annotation                                                                                                                                                                                                                                                             | Embedded value object                                                                                                                                                                                                                                                 |
| `"value_object_list"` | A `list[SomeVO]` annotation                                                                                                                                                                                                                                                       | List of embedded value objects                                                                                                                                                                                                                                        |
| `"value_object_set"`  | A `set[SomeVO]` annotation                                                                                                                                                                                                                                                        | Set of embedded value objects                                                                                                                                                                                                                                         |
| `"value_object_dict"` | A `dict[str, SomeVO]` annotation                                                                                                                                                                                                                                                  | Map of keys to embedded value objects                                                                                                                                                                                                                                 |
| `"has_one"`           | A `SomeEntity` annotation                                                                                                                                                                                                                                                         | 1:1 child association                                                                                                                                                                                                                                                 |
| `"has_many"`          | A `list[SomeEntity]` annotation                                                                                                                                                                                                                                                   | 1:N child association                                                                                                                                                                                                                                                 |
| `"reference"`         | The link that Protean adds from a child entity to its parent, or a link that the class declares                                                                                                                                                                                   | Link to another entity or aggregate                                                                                                                                                                                                                                   |

The builder derives the kind from what the field holds. A list over a plain type, such as `list[float]`, is a `standard` field of type `List`. Before v0.5.0, the IR also had the kinds `text`, `identifier`, `list`, `dict`, `status` and `custom`.

### Field Attributes

All possible keys (no single field has all of them):

| Attribute                              | Description                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| -------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `kind`                                 | Field kind discriminator (always present)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| `type`                                 | IR type name (present on `standard` and `auto` fields, omitted on associations, on value-object fields and on a field whose shared type supplies it)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| `shared_type`                          | FQN of the [shared type](#shared-types) the field is annotated with. The field then leaves out each key that the shared type supplies, such as `type`, `target` or `max_length` (added in v0.5.0)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `required`                             | Must have a value after construction                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| `nullable`                             | `true` on a field that accepts `None`. A field that rejects `None` leaves the key out, and the schema rejects `false`. A `has_many` or `reference` entry never carries the key, although a reference holds `None` until its child is attached (added in v0.5.0)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `identifier`                           | Marks the identity field                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `unique`                               | Uniqueness constraint                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `default`                              | Default value (see serialization rules below)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `description`                          | Human-readable description                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `max_length`, `min_length`             | The length bounds of a string, or the item or key count of a `List`, `Set` or `Dict` field or of a value-object collection (counts on `List` and `Dict` added in v0.4.0, on `Set` in v0.5.0). On an aggregate, entity or projection, an identifier that holds generated UUID text and declares no `max_length` records `max_length: 36` (added in v0.5.0). A `has_many` entry records a declared `min_length`, zero included. A child list declared by annotation with no default and no `min_length` records `min_length: 1`                                                                                                                                                                                                                                                                                                                                                                                     |
| `max_value`, `min_value`               | Value bounds. A `decimal.Decimal` bound on a field whose `type` is `Decimal` (a field annotated `decimal.Decimal`, or a field whose `serializer` returns `Decimal`) is written as a decimal string (`"0.01"`). An `Integer` field writes an integral `decimal.Decimal` or numeric-string bound as an integer. Any other `decimal.Decimal` bound, and a numeric-string bound on a `Float` field, is written as a float. An `int` or `float` bound stays a number. A field raises `ValidationError` when it is declared with a NaN or infinite bound, or with a bound that this rule would write as an infinite float or an integer with more digits than Python writes as text                                                                                                                                                                                                                                     |
| `greater_than`, `less_than`            | Exclusive value bounds: the bound itself fails. The builder writes them by the rule for `max_value` and `min_value`, so a `decimal.Decimal` bound on a field whose `type` is `Decimal` is a decimal string (added in v0.4.0)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `pattern`                              | Regular expression that the whole string value must match, as declared on `field()` (added in v0.4.0). It writes no `validators` entry                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `precision`, `scale`                   | Total digits and digits after the decimal point, on a `Decimal` field that sets them (added in v0.3.0)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `choices`                              | Allowed values, sorted by value. A field annotated with an `Enum` lists the values of the enum, and carries `enum_type`. A field annotated with an `Enum` that also declares a `choices` list gives only the values in that list. A field annotated with an `Enum` takes its `type` from the enum's values. Strings, numbers and booleans keep their type, so an `Integer` field lists integers. A `decimal.Decimal` choice is written as a decimal string, and a date or datetime choice as an ISO 8601 string. Equal values of different types, such as `True` and `1`, sort by type name. When the values cannot all be compared, such as strings mixed with numbers, they sort by type name and then by value                                                                                                                                                                                                 |
| `sanitize`                             | Present only for an explicit `sanitize=True` (declared intent); absent for an unset field, even one sanitized via a domain default                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `auto_now`                             | `true` on a `Date` or `DateTime` field that is set to the current time on every save (added in v0.3.0)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `auto_now_add`                         | `true` on a `Date` or `DateTime` field that is set to the current time on the save that creates the record (added in v0.3.0)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `timestamp`                            | `"create"` or `"save"` on a field declared with `timestamp(on=...)`. Such a field carries no `auto_now` or `auto_now_add` key (added in v0.5.0)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `enum_type`                            | FQN of the `Enum` class the field is annotated with. A `choices` list on a field with no `Enum` annotation gives no `enum_type` (added in v0.5.0)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `init`                                 | `false` on a field declared with `init=False`. Any other field leaves the key out (added in v0.5.0)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `frozen`                               | `true` on a field declared with `frozen=True`. Any other field leaves the key out (added in v0.5.0)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `computed`                             | `true` on a field that a [`@computed`](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#computed-fields) method declares. The entry has no `required` key. Any other field leaves `computed` out, and the schema rejects `false` (added in v0.5.0)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `error_messages`                       | The `error_messages` the field declares, with its keys as written. (added in v0.5.0)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| `validators`                           | One [validator entry](#validator-entries) per callable in `validators=`, in declared order (added in v0.5.0)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `content_type`                         | IR type of the items of a `List` or `Set` field, or of the values of a typed `Dict` field. An item or value type the IR has no type name for gives its Python name, such as `dict` or `Any`. On a value-object collection, the short name of the value object, with its FQN in `target`. When the item type accepts `None`, `content_type` names it with `None` removed                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| `content_types`                        | The sorted IR types of a collection's items or values when they can hold more than one type, such as `["Integer", "String"]` for \`dict\[str, int                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `content_nullable`                     | `true` on a collection whose item or value annotation accepts `None`, such as \`list\[str                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| `content_choices`, `content_enum_type` | The sorted values and the FQN of an `Enum` item or value type, such as `list[Size]` or `dict[str, Size]` (added in v0.5.0)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `content_shared_type`                  | FQN of the [shared type](#shared-types) of a collection's items or values, such as `CustomerId` in `list[CustomerId]`. The key sits beside `content_type` (added in v0.5.0)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `converter`, `serializer`              | The names of the two functions that `field(converter=..., serializer=...)` declares on a [custom class](https://docs.proteanhq.com/dev/reference/fields/custom-fields/#converter-and-serializer). A `functools.partial` gives the name of the function it wraps, and a callable object gives the name of its class. The field's `type` is the IR type of the serializer's return annotation (added in v0.5.0)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `transitions`                          | Map of each value to the values it may change to, on a field declared with `field(transitions=...)`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `auto_generated`                       | `true` for framework-injected fields                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| `target`                               | FQN of the associated element (associations), or of the value object a `value_object`, `value_object_list`, `value_object_set` or `value_object_dict` field holds                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `fields`                               | Map of field name to field entry, for the value object in `target`. A `value_object`, `value_object_list`, `value_object_set` or `value_object_dict` entry carries it when Protean built the value object from an entity or another value object and the domain does not register it. A fact event's child entity fields, its fields that hold a value object with a [`@computed`](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#computed-fields) method and a field that holds a class from `value_object_from_entity()` give such entries, and the fields of a grandchild nest inside them. When the field entry has a `shared_type` that holds such a value object, the `shared_types` entry holds the map and the field entry leaves it out. A value object that holds itself has no `fields` on the inner entry. The entry of a registered value object has no `fields` (added in v0.5.0) |
| `via`                                  | Name of the link on the child entity                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| `linked_attribute`                     | Identity field on the reference target                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `links`                                | On the `reference` entry that Protean adds to a child entity, a map from the domain name of each link to the attribute of the child that holds it, such as `{"order_id": "order_id"}` (added in v0.5.0)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |

A `value_object`, value-object collection, `has_one` or `has_many` entry also carries `init`, `frozen`, `error_messages`, `validators` and `description` when the field declares them.

### Validator Entries

Each entry in `validators` describes one callable:

```
"validators": [
  {"name": "shop.orders.check_sku", "hash": "sha256:<hex digest>"},
  {
    "name": "protean.fields.validators.MinLengthValidator",
    "hash": "sha256:<hex digest>",
    "args": {"min_length": 3}
  }
]
```

| Key    | Description                                                                                                                                                                                               |
| ------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `name` | `module.qualname` of a function or lambda. The FQN of the class of a validator object. `functools.partial(<name>)` for a partial                                                                          |
| `hash` | The [source hash](#source-hash). Absent when Python cannot return the source, such as for a built-in function or a lambda built by `exec`                                                                 |
| `args` | The arguments the validator was built with, in JSON form. A validator object gives the attribute named like each `__init__` parameter. A partial gives the arguments it binds. Absent when there are none |

An argument takes the JSON form a field default takes: a `Decimal` becomes a decimal string, a date an ISO 8601 string, an `Enum` its value, and a set a list ordered by each item's canonical JSON text. A compiled regular expression gives its pattern text. The flags passed to `re.compile` go into an inline group at its start, so `re.compile("x+", re.IGNORECASE)` gives `(?i)x+`.

Building the IR raises `IncorrectUsageError` in these cases:

- A validator object keeps an `__init__` argument under another attribute name.
- A validator object's `__init__` takes `*args`.
- A partial binds a value into the `*args` of the function it wraps.
- A partial binds arguments that the signature of the function it wraps cannot name.
- An argument holds a value outside the types a field annotation accepts, such as a callable, a tuple or an `Enum` member whose value is a tuple.

A bound method records no `args`. A validator object whose class takes its arguments in `__new__` and defines no `__init__` records no `args` either. A change to the arguments of either one leaves its entry unchanged.

### Default Value Serialization

| Scenario                                                 | IR Representation                                                                                                         |
| -------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------- |
| Immutable literal                                        | JSON value: `"PENDING"`, `0`, `false`                                                                                     |
| `None` as explicit default                               | `"default": null`                                                                                                         |
| No default specified                                     | Key omitted                                                                                                               |
| Callable (`datetime.now`)                                | `"default": "<callable>"`                                                                                                 |
| Default of a field with a `converter` and a `serializer` | The serializer's output for the converted default: `10` for `"SAVE10"` when the serializer returns the number of the code |

### Type Names

Data fields use these type names: `String`, `Integer`, `Float`, `Decimal`, `Boolean`, `Date`, `DateTime`, `Time`, `Duration`, `UUID`, `Bytes`, `List`, `Set` and `Dict`. An `auto()` field has the type of its annotation: `int` gives `Integer`, `str` gives `String` and `uuid.UUID` gives `UUID`. The `id` that Protean adds to an aggregate, an entity or a projection has the type of the domain's `identity_type`: `Integer` for `integer`, `String` for `string` and `UUID` for `uuid`. The copy of that `id` in a fact event, or in a value object built with `value_object_from_entity()`, has the same type. An `Enum` field has the type of its values, so an enum with integer values gives `Integer`. `Decimal` was added in v0.3.0. Earlier versions recorded a `Decimal` field as `String`. v0.5.0 added `Time`, `Duration`, `UUID`, `Bytes` and `Set`, and removed `Text`, `Identifier`, `Status` and `Auto`. Association fields omit `type`, the `target` FQN provides type information.

______________________________________________________________________

## Handler Wiring

### Uniform Handler Format

All handler method values are **lists**, even when cardinality is 1:1. The domain constraint (e.g., commands must have exactly one handler) is enforced by the framework, not the IR shape.

```
{
  "handlers": {
    "<__type__ string>": ["method_name"],
    "$any": ["wildcard_method"]
  }
}
```

**One exception:** `apply_handlers` on event-sourced aggregates use event **FQN** as keys and single strings as values (not lists), since each event maps to exactly one `@apply` method.

### Subscription Block

Present on command handlers, event handlers, projectors, and process managers:

```
{
  "subscription": {
    "type": "stream",
    "profile": "production",
    "config": {}
  }
}
```

| Key       | Values                                                                                        | Description                                                       |
| --------- | --------------------------------------------------------------------------------------------- | ----------------------------------------------------------------- |
| `type`    | `"stream"`, `"event_store"`, `null`                                                           | Subscription mechanism, in lower case. `null` = framework default |
| `profile` | `"production"`, `"fast"`, `"batch"`, `"debug"`, `"projection"`, a custom profile name, `null` | Configuration preset, in lower case. `null` = framework default   |
| `config`  | dict                                                                                          | Handler-specific overrides. Empty `{}` = no overrides             |

The subscription block is always fully present. Unlike sparse field attributes, `null` here means "use framework defaults", a semantically meaningful value.

### Process Manager Handler Map

Process managers extend the handler format with lifecycle metadata:

```
{
  "handlers": {
    "Ordering.OrderPlaced.v1": {
      "methods": ["on_order_placed"],
      "start": true,
      "end": false,
      "correlate": "order_id"
    }
  }
}
```

| Attribute   | Description                                                        |
| ----------- | ------------------------------------------------------------------ |
| `methods`   | Handler method names                                               |
| `start`     | Whether this handler initiates a new process instance              |
| `end`       | Whether this handler completes the process                         |
| `correlate` | String (same-name mapping) or dict (`{"pm_field": "event_field"}`) |

### Command→Event Causality

The IR does not capture per-command event causality. Events are raised within aggregate methods, and handler logic is conditional. A static declaration cannot capture which events a given command causes. Consumers can reconstruct the flow graph by combining command→handler, handler→aggregate, aggregate→events, and event→handler mappings.

______________________________________________________________________

## Projections & Read Side

Projections live outside `clusters` because they may combine data from multiple aggregate streams.

```
{
  "projections": {
    "<projection_fqn>": {
      "database_models": { },
      "projection": { },
      "projectors": { },
      "queries": { },
      "query_handlers": { }
    }
  }
}
```

**Projection** elements include `options` (provider, cache, schema_name, order_by, limit), `identity_field`, and `fields`.

**Projectors** specify `projector_for` (FQN), `aggregates` (sorted list of aggregate FQNs), `stream_categories`, `subscription`, and `handlers`. A projector registered with `sequential_by` carries it as a non-empty string naming the partition key field. The key is absent when the option is unset.

**Queries** carry `__type__` but **not** `__version__`, because queries are local read-side operations, not cross-context messages. Format: `{Domain}.{ClassName}`.

**Query handlers** have standard handler maps keyed by query `__type__`.

**Database models** registered with `part_of` naming the projection have the shape of a cluster's database models, with `part_of` and `element` set to the projection FQN. The `database_models` key is absent when the projection has no database model.

______________________________________________________________________

## Cross-Cutting Flows

The `flows` section captures elements spanning aggregate boundaries.

### Domain Services

Domain services have `part_of` as a sorted list of 2+ aggregate FQNs and carry `invariants`.

### Process Managers

Process managers are stateful, event-driven coordinators. They include:

- `fields` (persistent state). A process manager has no `identity_field`.
- `stream_categories` (what they subscribe to)
- `handlers` with lifecycle metadata (`start`, `end`, `correlate`). Each handler's `correlate` entry records how Protean finds an instance.
- `transition_event` (auto-generated event: `fqn` and `__type__` only)
- `sequential_by` (optional boolean). `true` means the process manager opted in to partitioning: each handled event's stream category is partitioned by the event field that its handler's `correlate` maps to the correlation value. `false` has the same effect as leaving the option unset. The key is absent when the option is unset. See [`sequential_by`](https://docs.proteanhq.com/dev/reference/server/sequential-by/index.md) for the runtime guarantee.

### Subscribers

Subscribers consume messages from external brokers. They carry `broker` and `stream`, minimal metadata reflecting the framework's simple `__call__(payload: dict)` entry point.

______________________________________________________________________

## Contracts (Published Language)

The `contracts` section summarizes the bounded context's published events:

```
{
  "contracts": {
    "events": [
      {
        "__type__": "Ordering.OrderPlaced.v1",
        "fqn": "ecommerce.ordering.OrderPlaced"
      }
    ]
  }
}
```

- Events are sorted by `__type__`
- Only events can be published; commands are always internal
- The section is derived. It contains no information not in the clusters
- It may be omitted when the domain has no published events

______________________________________________________________________

## Enrichers

The `enrichers` section lists the enrichers registered on the domain, by kind. An enricher is a function the framework calls on every message or save: an aggregate enricher sets fields on an aggregate just before it is persisted, and a command or event enricher adds keys to a message's metadata. Each entry is the enricher's qualified name (`module.qualname`). A `functools.partial` is recorded as `functools.partial(module.qualname)` of the function it wraps. Any other callable object without its own `__qualname__` is named by its class.

```
{
  "enrichers": {
    "aggregate": ["ecommerce.audit.stamp_actor"],
    "command": ["ecommerce.audit.add_request_id"]
  }
}
```

- Each list keeps registration order, because enrichers run in that order and a later one can overwrite what an earlier one set
- A kind with no enrichers is left out, and the section is omitted when the domain registers none (added in v0.3.0)
- `protean ir diff` reports a kind whose list changed, including a change of order, with the old and new lists. Two lambdas in one module, or two instances of one class, get the same name, so a swap between them is not reported
- Domain traversal loads the root directory's files first, then each subdirectory in name order, with the files in each directory sorted by name. As a result, traversed modules register their enrichers in the same order on every machine

______________________________________________________________________

## Upcasters

The `upcasters` section lists the upcaster edges registered on the domain. An upcaster converts a stored event payload from one version to the next. Each key is an event's class name, the `Name` part of its `Domain.Name.vN` type string. `domain.init()` raises `ConfigurationError` for two events or commands with one class name, so each key names one event. Each value lists the edges as `from_version` and `to_version` pairs.

```
{
  "upcasters": {
    "OrderPlaced": [
      { "from_version": 1, "to_version": 2 },
      { "from_version": 2, "to_version": 3 }
    ]
  }
}
```

- The edges of each event are sorted by `from_version`, then `to_version`
- The section is omitted when the domain registers no upcasters
- The `UPCASTER_GAP` diagnostic and the compatibility checker read the edges from this section

______________________________________________________________________

## Value Objects Across Aggregates

A VO declared `part_of=Order` appears in the Order cluster, even if Payment also references it. The Payment field references the VO by FQN. Cross-cluster references are valid. The IR builder places each VO in four steps, and a VO that an earlier step places keeps that cluster:

1. A VO that declares `part_of` goes to that aggregate.
1. A VO that an aggregate or entity holds in a `value_object`, `value_object_list`, `value_object_set` or `value_object_dict` field goes to that aggregate.
1. A VO that a command or event holds in one of those four kinds of field goes to the message's aggregate. The builder scans commands before events, each in registration order.
1. A VO that a placed VO holds in one of those four kinds of field goes to the holder's cluster. The builder visits VOs breadth-first, starting with the ones the first three steps placed, in the order they placed them. It visits each VO once.

If none of the four steps places the VO, the IR lists it in the top-level `value_objects` section and in the elements index. An abstract or internal VO is left out of the `value_objects` section.

______________________________________________________________________

## Unplaced Value Objects

The `value_objects` section holds the value objects that no aggregate cluster places, keyed by FQN. A value object with no `part_of` that only projections hold is one example, and a value object that nothing holds is another. Each entry has the same shape as a value object entry in a cluster, with `part_of` set to `null`:

```
{
  "value_objects": {
    "ecommerce.addresses.ShippingAddress": {
      "element_type": "VALUE_OBJECT",
      "fields": {
        "city": {"kind": "standard", "max_length": 255, "type": "String"}
      },
      "fqn": "ecommerce.addresses.ShippingAddress",
      "invariants": {"post": [], "pre": []},
      "module": "ecommerce.addresses",
      "name": "ShippingAddress",
      "part_of": null
    }
  }
}
```

- A value object that a cluster places never appears in this section
- An abstract value object is left out, because nothing instantiates it
- A value object registered as internal to the framework is left out
- The section is omitted when every value object that is neither abstract nor internal has a cluster, so such a domain keeps the same IR and checksum
- Schema generation writes each entry to `schemas/value_objects/`, and `protean ir diff` and `protean check` read the section as they read a cluster's value objects

______________________________________________________________________

## Shared Types

A shared type is a field type that a `type` statement names, such as `type OrderId = Annotated[str, field(max_length=8)]`. The `shared_types` section lists each shared type that a field in the IR names in `shared_type` or `content_shared_type`, and each shared type that a listed one is built from or holds as its item type. The key is the FQN of the shared type: its module, then its name. The section was added in v0.5.0.

```
{
  "shared_types": {
    "ecommerce.ordering.OrderId": {
      "max_length": 8,
      "name": "OrderId",
      "targets": ["ecommerce.ordering.Order"],
      "type": "String"
    }
  }
}
```

Each entry has these keys:

| Key                                                                   | Description                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| --------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `name`                                                                | The name in the `type` statement                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `targets`                                                             | Sorted FQNs of the aggregates whose identifier field names this shared type in `shared_type`. The list is empty when there are none. An abstract aggregate counts, and an entity adds no target                                                                                                                                                                                                                                                                                                |
| `type`, `target`, `content_type`, `enum_type` and the other type keys | The keys that a field of the same base type records                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `max_length`, `description`, `validators` and the other options       | The options that the shared type's own `field()` sets                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `converter`, `serializer`                                             | The function names. Each key appears when this shared type's own `field()` sets the option. When the shared type and the ones it is built from set both options, `type` is the IR type of the serializer's return annotation. When they set only one, `type` is `String`. A field or a shared type that adds the other option records its stored `type`, and leaves `type` out when that is `String` too. A field leaves out each of the two keys that its shared type holds (added in v0.5.0) |
| `shared_type`                                                         | FQN of the inner shared type, on a shared type built from another one. The entry then holds only the options of its own `field()`                                                                                                                                                                                                                                                                                                                                                              |
| `content_shared_type`                                                 | FQN of the shared type of the items, on a collection                                                                                                                                                                                                                                                                                                                                                                                                                                           |

A field annotated with a shared type names it in `shared_type`:

```
"order_id": {
  "kind": "standard",
  "min_length": 1,
  "required": true,
  "shared_type": "ecommerce.ordering.OrderId"
}
```

- The field records `kind`, `shared_type`, the options its own declaration writes, and the keys that depend on the declaration: `nullable`, `required`, `default`, `auto_generated`, the `max_length` of a generated identifier, and a `min_length` of 1
- That `min_length` appears on a string that does not accept `None`, and on a collection with no default, when neither the field nor its shared type declares a `min_length`. A string accepts `None` when the field's annotation or the shared type holds `| None`. An Enum field gets no `min_length`
- A plain assignment (`CustomerId = str`) gives the type no name, so a field annotated with it records no `shared_type`
- The fields of a fact event record no `shared_type`
- When a subclass assigns an inherited field a plain value with no annotation, such as `email = "none"`, the subclass's field records its own `type` and no `shared_type`. The field enforces the shared type's options, and its entry lists them
- Building the IR raises `IncorrectUsageError` when two `type` statements with the same FQN give different entries. It also raises when a quoted type inside a shared type, such as `list["Address"]`, names different types in two of the elements that use it

### Resolving a field

A consumer that needs a field's type or options reads the field together with its shared type. `resolve_shared_types()` in `protean.ir.shared_types` returns a copy of an IR in which each field also carries the keys of its shared type. Only a value object field, or a collection of value objects, gets `target` and `fields`. A process manager field that holds a value object through a shared type keeps its own `type` and gets neither key.

The function combines the keys in this order:

1. It starts from the innermost shared type and adds each outer one, then the field.
1. It joins the `validators` lists, with the inner type's validators first.
1. It merges `error_messages` by key. The outer text wins.
1. For any other key, the outer value wins.

The function leaves `content_shared_type` as written. To read the options of an item, look up that name in `shared_types`. When the entry has a `shared_type`, follow that name to the next entry until an entry has none, and combine the entries in the order above.

The function raises `ValueError` when a field or an entry names a shared type that the section does not hold, and when a shared type is built from itself. It also raises `ValueError` when the section, an entry or an entry's `error_messages` is not a mapping, and when an entry's `validators` is not a list. Pass each IR once, because a second pass repeats the shared validators.

______________________________________________________________________

## Elements Index

A flat lookup table mapping element types to sorted FQN lists:

```
{
  "elements": {
    "AGGREGATE": ["ecommerce.ordering.Order"],
    "COMMAND": ["ecommerce.ordering.PlaceOrder"],
    "EVENT": ["ecommerce.ordering.OrderPlaced"],
    ...
  }
}
```

- Keys are `DomainObjects` enum values (uppercase)
- Empty lists are included for types with no instances
- Spans all sections (clusters, projections, flows, value_objects)
- Derived, not canonical. Sections are the source of truth

______________________________________________________________________

## Identifiers

### Fully Qualified Name (FQN)

Every element is identified by `cls.__module__ + "." + cls.__qualname__`. FQNs are deterministic, human-readable, and match the registry lookup key.

### Message Type String (`__type__`)

Commands and events carry `{domain.camel_case_name}.{class_name}.{version}` for message routing. FQN is structural identity; `__type__` is behavioral identity. They serve different purposes and evolve independently.

All cross-references (e.g., `part_of`, `target`) use FQNs. Handler maps use `__type__` strings as keys. Apply handlers use FQNs.

______________________________________________________________________

## Determinism Guarantees

### Key Ordering

All dictionary keys are sorted alphabetically at every level: top-level sections, elements within sections, fields, handler maps, options, and field attributes.

### List Ordering

All lists are sorted: FQNs alphabetically, `choices` by value (with the type-name order described for `choices` above), handler method names alphabetically, invariant entries by name, contracts by `__type__`. The `enrichers` lists keep registration order, because the order changes what a save or a message ends up with. A `validators` list keeps declared order, because the validators run in that order.

### Value Normalization

- Strings preserve declared case
- Numbers use standard JSON formatting; floats and integers are distinct (`0.0` vs `0`)
- Optional attributes with null/default values are omitted (sparse)
- Empty dicts `{}` are included for empty cluster sub-sections
- Empty lists `[]` are included in the elements index
- `invariants` blocks always include both `pre` and `post` keys

### Excluded from Determinism

- `generated_at`: Always differs
- `checksum`: Derived from content (excluded from its own computation)

______________________________________________________________________

## Extension Points

**New top-level sections** can be added in minor versions. Existing consumers ignore them.

**New element types** get an `element_type` discriminator and are placed in the appropriate section.

**New attributes** on existing elements are added as optional keys.

**New field kinds** (e.g., `"json"`, `"encrypted"`) can be introduced. Consumers that don't recognize a kind treat the field as opaque metadata.

**State machines** (future): Fields with `choices` implicitly define state vocabulary. A future version may add explicit transition declarations.

**Evolution tracking** (future): Event version transitions and upcaster chain metadata.

______________________________________________________________________

## Diagnostics

```
{
  "diagnostics": [
    {
      "code": "UNHANDLED_EVENT",
      "element": "banking.accounts.AccountClosed",
      "level": "warning",
      "message": "Event AccountClosed has no registered handler"
    }
  ]
}
```

| Field     | Type   | Description                         |
| --------- | ------ | ----------------------------------- |
| `code`    | string | Machine-readable identifier         |
| `element` | string | FQN of the related element          |
| `level`   | string | `"error"`, `"warning"`, or `"info"` |
| `message` | string | Human-readable description          |

Diagnostics are included in checksum computation (same domain = same diagnostics). They do not affect IR validity. An IR with error-level diagnostics is still a valid document.

### Diagnostics in Checksum

Diagnostics are deterministic (same domain = same diagnostics) and included in the checksum, except for each diagnostic's `teaching_skills` key. Protean adds that key only when the optional developer-experience skill pack is installed. Leaving it out keeps the checksum the same with and without the pack. Upgrading Protean may introduce new diagnostic rules, changing the checksum. The expected workflow: upgrade → regenerate IR → review diff → commit.

______________________________________________________________________

## JSON Schema

The complete JSON Schema (Draft 2020-12) for IR v0.5.0 is available at:

- **In the package**: `protean.ir.SCHEMA_PATH` (`src/protean/ir/schema/v0.5.0/schema.json`)
- **Canonical URL**: `https://docs.proteanhq.com/assets/ir/v0.5.0/schema.json`, also available as `protean.ir.SCHEMA_URL`

### Reference Examples

Two reference IR documents are included in the package at `protean.ir.EXAMPLES_DIR`:

- **Fidelis** (`fidelis-ir.json`): A banking domain with an event-sourced `Account` aggregate, demonstrating apply handlers, compliance event handlers, and a diagnostic warning for an unhandled event.
- **Ordering** (`ordering-ir.json`): An e-commerce domain with two aggregates (`Order` and `Payment`), demonstrating entities, value objects, a shared identity type, fact events, a cross-aggregate process manager, projections with queries, and an external subscriber.
