# `protean schema`

The `protean schema` command group generates and inspects schemas for data-carrying domain elements: aggregates, entities, value objects, commands, events, and projections. `protean schema generate` writes JSON Schema (Draft 2020-12) by default, and Avro or Protobuf with `--format`.

All commands accept either `--domain` (live domain module) or `--ir` (serialized IR file) as input.

## Commands

| Command                   | Description                                                                 |
| ------------------------- | --------------------------------------------------------------------------- |
| `protean schema generate` | Generate JSON Schema, Avro or Protobuf files for all data-carrying elements |
| `protean schema show`     | Display the JSON Schema for a specific element                              |
| `protean schema render`   | Render index DDL artifacts (with `--indexes`)                               |

______________________________________________________________________

## `protean schema generate`

Generates JSON Schema files for every data-carrying element in the domain and writes them to the output directory.

```
# From a live domain
protean schema generate --domain=my_app.domain

# From a serialized IR file
protean schema generate --ir=domain-ir.json

# Custom output directory
protean schema generate --domain=my_app.domain --output=build
```

**Options**

| Option           | Description                                         | Default    |
| ---------------- | --------------------------------------------------- | ---------- |
| `--domain`, `-d` | Path to the domain module (e.g. `my_app.domain`)    |            |
| `--ir`           | Path to an IR JSON file                             |            |
| `--output`, `-o` | Root output directory                               | `.protean` |
| `--format`, `-f` | Output format: `json`, `avro`, `protobuf`, or `all` | `json`     |

Either `--domain` or `--ir` is required; they are mutually exclusive.

**Formats.** `--format avro` emits Avro `{name}.v{version}.avsc` records (unions with `null` for fields that accept `None`, and the defaults in the [Avro types and defaults table](#optional-fields); the `date` logical type for a `date` field, a plain `string` for a `datetime` field and for a `str` identity field, the `uuid` logical type for a `uuid.UUID` field, and the `decimal` logical type for a `Decimal` field that sets a positive `precision` no smaller than its `scale`; a `dict` of scalar values is a map of the value's Avro type; a value object or entity with a file of its own is named by fullname, so a reader loads its file first, except under a [shared name](#shared-names) and inside a cycle of elements that refer to each other, where each file nests every record of the cycle; a value object that Protean built from an entity or another value object and the domain does not register is a nested record). `--format protobuf` emits proto3 `{name}.v{version}.proto` messages with `optional`/`repeated` labels, `string` for a `date` field, `.google.protobuf.Timestamp` for a `datetime` field, `string` for a `Decimal` field, `bytes` for a `bytes` field, and a map of the value's Protobuf type for a `dict` of scalar values. Protean assigns field numbers deterministically in sorted field-name order, so re-generating an *unchanged* schema is byte-identical. Adding or removing a field can move the numbers of the fields that sort after it. Renaming a field can move its own number and the numbers of the fields between its old and new name. `protean ir diff` checks an event's numbers, as [Breaking change rules](https://docs.proteanhq.com/dev/reference/compatibility/#breaking-change-rules) describes. The Avro and Protobuf formats are compiler backends for schema *emission*, and runtime binary encode/decode is out of scope. Protean does not carry field-level constraints (choices/enums, min/max) into either format.

**Protobuf imports.** Each value object and entity that the domain registers has its own file. A value object that Protean built from an entity or another value object and the domain does not register is a nested message in each file that uses it. A registered value object that [shares its name](#shared-names) with a nested one is nested too. For any other registered value object or entity outside an import cycle, the file imports the type's file by its path under `schemas/`. It names the type by its full name with a leading dot, such as `.shared.kernel.Money`. The leading dot tells `protoc` to resolve the name from the root package. Compile the files with `-I <output>/schemas`, for example `protoc -I .protean/schemas --descriptor_set_out=out.pb $(find .protean/schemas -name '*.proto')`. A value object that belongs to no aggregate cluster, such as one with no `part_of` that only projections use, is written to `schemas/value_objects/`, and a file that uses it imports it from there. Value objects or entities that refer to each other, such as entities that hold each other as child entities, would import each other in a cycle, which `protoc` rejects, so each is defined as a nested message inside the file that uses it.

The command fails with an error when two elements would be written to the same file, for example two value objects with the same class name in one cluster, or two value objects with the same class name that belong to no cluster.

`--format protobuf` and `--format all` also fail when [the item or value type of a field accepts `None`](#optional-fields), as in `tags: list[str | None]`. After this failure:

- With `--format protobuf`, `schemas/` keeps the files of the last run.
- With `--format all`, `schemas/` holds the JSON and Avro files of this run and no `.proto` file.
- The command has not written `ir.json`.

`--format all` emits every format into one `schemas/` tree in a single pass. Each element gets its JSON, Avro, and Protobuf files with distinct extensions, so no format overwrites another. Together with [`protean events catalog`](https://docs.proteanhq.com/dev/reference/cli/data/events/index.md), `--format all` is the first step toward a local schema registry.

**Output structure**

Schemas are written to `<output>/schemas/`, grouped by aggregate cluster. Projections go under `projections/`, and value objects that belong to no cluster go under `value_objects/`:

```
.protean/
├── ir.json
└── schemas/
    ├── Order/
    │   ├── aggregates/
    │   │   └── Order.v1.json
    │   ├── commands/
    │   │   └── PlaceOrder.v1.json
    │   ├── entities/
    │   │   └── LineItem.v1.json
    │   ├── events/
    │   │   └── OrderPlaced.v2.json
    │   └── value_objects/
    │       └── Money.v1.json
    ├── projections/
    │   └── OrderDashboard.v1.json
    └── value_objects/
        └── ShippingAddress.v1.json
```

Filenames include the element version for events and commands. Other elements default to `v1`. The `schemas/` directory is cleared on each run to remove stale files.

The `ir.json` written alongside the schemas is a canonical baseline, byte-identical to `protean ir show --canonical`. It omits the volatile `generated_at` timestamp, so a committed `.protean/ir.json` only changes when the domain contract changes.

______________________________________________________________________

## `protean schema show`

Displays the JSON Schema for a single element, looked up by short name or fully qualified name (FQN).

```
# By short name
protean schema show OrderPlaced --domain=my_app.domain

# By FQN
protean schema show my_app.ordering.OrderPlaced --domain=my_app.domain

# Raw JSON (for piping)
protean schema show OrderPlaced --domain=my_app.domain --raw

# From an IR file
protean schema show OrderPlaced --ir=domain-ir.json --raw
```

With `--raw`, the JSON is written to stdout while logs go to stderr, so the output is safe to pipe (`protean schema show ... --raw | jq`).

When the domain or the IR file fails to load, the command writes the error to stderr, leaves stdout empty and exits 1.

**Options**

| Option           | Description                                   | Default |
| ---------------- | --------------------------------------------- | ------- |
| `--domain`, `-d` | Path to the domain module                     |         |
| `--ir`           | Path to an IR JSON file                       |         |
| `--raw`          | Output plain JSON without syntax highlighting | `false` |

**Arguments**

| Argument  | Description                                                             |
| --------- | ----------------------------------------------------------------------- |
| `element` | Element short name (e.g. `OrderPlaced`) or FQN (e.g. `app.OrderPlaced`) |

**Disambiguation**

If multiple elements share the same short name, the command lists all matching FQNs and asks you to use the full FQN:

```
Multiple elements match 'Order':
  ecommerce.ordering.Order
  ecommerce.shipping.Order

Use the full FQN to disambiguate.
```

______________________________________________________________________

## `protean schema render`

Renders the index declarations on a domain's aggregates and entities to per-dialect `CREATE INDEX` DDL files. It never executes DDL. It writes `.sql` artifacts for review or for application through your own migration tooling.

```
# Render index DDL for the default dialects
protean schema render --indexes --domain=my_app.domain

# Restrict to specific dialects
protean schema render --indexes --domain=my_app.domain --dialects=postgresql,sqlite

# Custom output directory
protean schema render --indexes --domain=my_app.domain --output=build
```

**Options**

| Option           | Description                                                                                                           | Default                         |
| ---------------- | --------------------------------------------------------------------------------------------------------------------- | ------------------------------- |
| `--indexes`      | Render index DDL (required; nothing is applied without it)                                                            | `false`                         |
| `--domain`, `-d` | Path to the domain module (e.g. `my_app.domain`)                                                                      |                                 |
| `--dialects`     | Comma-separated dialects to render (`postgresql`, `sqlite`, `mssql`, `mysql`, `mariadb`); an unknown name is rejected | `postgresql,sqlite,mssql,mysql` |
| `--output`, `-o` | Root output directory                                                                                                 | `.protean`                      |

`--indexes` requires `--domain`: rendering partial-index predicates needs the live `Index` declarations (the `Q` objects), which an IR file does not carry.

`--dialects` accepts only the dialects the framework renders DDL for: `mariadb`, `mssql`, `mysql`, `postgresql`, and `sqlite`. A name outside that set (`oracle`, or a typo like `postgres`) exits with an error naming the accepted set. Protean has no compiler for such a dialect. Accepting the name would produce a file named for a dialect that Protean never rendered.

MariaDB is not in the default set. It is accepted when you ask for it, and its `CREATE INDEX` output matches MySQL's for the index forms Protean emits.

A database model's `schema_name` names the table in the rendered statements, in the default index names and in the output file name. The renderer reads the model registered for the dialect's database type, or a model registered with no database type. For the `mariadb` dialect, the renderer reads the model registered for `mysql`. The same model supplies the `Index.from_sql` statements whose dialect matches the requested dialect exactly, after the portable indexes. A raw index renders for MariaDB only when it names `mariadb`.

**Output structure**

One `.sql` file per table name per dialect is written under `<output>/schemas/<cluster>/`. Elements whose statements name the same table get one file, and a dialect that renders no index statement gets none:

```
.protean/
└── schemas/
    └── Order/
        ├── order.indexes.postgresql.sql
        └── order.indexes.sqlite.sql
```

Each file is headed with the element FQN and dialect, followed by the `CREATE INDEX` statements. Dialects that do not support a partial `where=` or covering `include=` emit a full index instead. See [Indexes](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/index.md) for the declaration syntax and dialect support matrix.

______________________________________________________________________

## Schema format

### Schema structure

Each generated schema is a standard JSON Schema object with Protean-specific metadata in `x-protean-*` extension fields:

```
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "OrderPlaced",
  "type": "object",
  "properties": {
    "order_id": { "type": "string", "minLength": 1 },
    "customer_name": { "type": "string", "maxLength": 255, "minLength": 1 },
    "total": { "type": "number" }
  },
  "required": ["customer_name", "order_id", "total"],
  "x-protean-element-type": "event",
  "x-protean-fqn": "my_app.ordering.OrderPlaced",
  "x-protean-aggregate": "my_app.ordering.Order",
  "x-protean-version": 1,
  "x-protean-type": "Ordering.OrderPlaced.v1"
}
```

#### Extension fields

| Field                        | Description                                                                           |
| ---------------------------- | ------------------------------------------------------------------------------------- |
| `x-protean-element-type`     | Element kind: `aggregate`, `entity`, `value_object`, `command`, `event`, `projection` |
| `x-protean-fqn`              | Fully qualified name in the domain                                                    |
| `x-protean-aggregate`        | FQN of the owning aggregate                                                           |
| `x-protean-version`          | Event/command version number                                                          |
| `x-protean-type`             | Message type string                                                                   |
| `x-protean-published`        | `true` if the event is part of the published contract                                 |
| `x-protean-is-fact-event`    | `true` if auto-generated from aggregate changes                                       |
| `x-protean-auto-generated`   | `true` if generated by the framework                                                  |
| `x-protean-identity-field`   | Identity field name (aggregates, entities and projections)                            |
| `x-protean-is-event-sourced` | `true` if the aggregate uses event sourcing                                           |
| `x-protean-indexes`          | The element's portable index declarations, present only when it declares indexes      |

#### Nested structures

`protean schema show` and `generate_schemas` return one self-contained schema per element. Every value object and entity that the element's fields reference, directly or through another referenced element, is resolved as a `$defs` entry with `$ref` pointers. Each `$defs` key is the referenced element's fully qualified name:

```
{
  "properties": {
    "shipping_address": { "$ref": "#/$defs/my_app.ordering.ShippingAddress" }
  },
  "$defs": {
    "my_app.ordering.ShippingAddress": {
      "type": "object",
      "properties": {
        "street": { "type": "string", "maxLength": 255, "minLength": 1 },
        "city": { "type": "string", "maxLength": 100, "minLength": 1 }
      },
      "required": ["city", "street"]
    }
  }
}
```

A fact event's schema lists the fields of each child entity that the aggregate holds, alone or in a list, and the fields of that entity's own children. It leaves out the link from a child entity to its parent. Protean builds a value object from each child entity, such as `ItemValueObject` from `Item`. The JSON Schema defines it in the event's `$defs`, the Avro schema in a nested record and the Protobuf schema in a nested message.

Protean also builds a value object for a fact event field that holds a value object with a [`@computed`](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#computed-fields) method at any depth, such as `MoneyValueObject` from `Money`. It lists each computed value as a plain field, and the schemas define it in the same places.

Two entities with one class name give their value objects one fully qualified name, such as `abc.ItemValueObject`. When their fields differ and one schema would define both, the generator raises `ValueError`. When two written files each define one of them, the generator raises nothing. The Avro specification forbids two definitions of one name in a schema, so an Avro parser may refuse a schema that refers to both files. Give two entities distinct names.

A `dict` field whose values are a value object, such as `dict[str, Address]`, refers to the value object's `$defs` entry from `additionalProperties`:

```
{
  "address_book": {
    "type": "object",
    "additionalProperties": { "$ref": "#/$defs/my_app.ordering.Address" }
  }
}
```

A value object that a `dict[str, Address]` field and an `Address` field both use gets one `$defs` entry. The in-memory Avro schema writes the field as a `map` whose `values` is the `Address` record. The in-memory Protobuf schema writes a `map` whose value type is the `Address` message. A `dict[str, Any]` field stays a map of untyped values: `{"type": "object"}`, `{"type": "map", "values": "string"}` and `map<string, string>`.

A `dict` whose values are a scalar type, such as `dict[str, int]`, writes its value type under `additionalProperties`:

```
{
  "counts": {
    "type": "object",
    "additionalProperties": { "type": "integer" },
    "minProperties": 1
  }
}
```

A dict value gets the same schema as a list item of that type. The value that `to_dict()` writes for the field validates against this schema. The Avro and Protobuf schemas write a `dict` whose values are a scalar type as a map of that type's Avro or Protobuf type: `dict[str, int]` is `{"type": "map", "values": "long"}` in Avro and `map<string, int64>` in Protobuf.

A value object can hold another value object, in a field annotated with the value object class or in a typed `dict` field. When the holder is in an aggregate's cluster, the nested value object gets its own `$defs` entry, and the holder's field refers to it:

```
# fragment
from protean import ValueObject


class Geo(ValueObject):
    lat: float | None = None


class PriceBook(ValueObject):
    geo: Geo | None = None
```

```
{
  "my_app.ordering.PriceBook": {
    "type": "object",
    "properties": {
      "geo": {
        "anyOf": [{ "$ref": "#/$defs/my_app.ordering.Geo" }, { "type": "null" }]
      }
    }
  }
}
```

The in-memory Avro schema writes `geo` as the `Geo` record, and the in-memory Protobuf schema writes a `Geo` message field. The files that `protean schema generate` writes refer to the `Geo` file instead, as [References between written files](#references-between-written-files) shows. A value object can refer to itself, such as `parent: "Node | None" = None`. The field refers to the value object's own `$defs` entry, record or message.

#### References between written files

`protean schema generate` writes each value object and entity that the domain registers to its own file. Another file that holds one refers to that file, except in the cases under [Shared names](#shared-names) and [Cycles](#cycles). A value object that Protean built from an entity or another value object and the domain does not register has no file. Each file that holds one defines it, as [Nested structures](#nested-structures) shows. `protean schema show`, `generate_schemas` and `generate_avro_schemas` keep the self-contained form, with `$defs` and nested records.

A written JSON Schema file holds a `$ref` to the referenced file's path, relative to the referencing file:

```
{
  "properties": {
    "shipping_address": { "$ref": "../value_objects/ShippingAddress.v1.json" }
  }
}
```

JSON Schema 2020-12 resolves a relative `$ref` against the location of the file that holds it. A validator therefore needs every file of the tree, keyed by its location. With Python's `jsonschema`, load the tree into a `referencing.Registry`, as [Validating payloads](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-generation/#validating-payloads) shows.

A written Avro file names the referenced record by its full name, `namespace.Name`, and leaves out its definition:

```
{ "name": "shipping_address", "type": "my_app.ordering.ShippingAddress" }
```

Avro has no import between files. A reader parses each referenced file before the file that names its record. These loaders take the files in that order:

- **fastavro:** `fastavro.schema.load_schema_ordered()` takes a list of paths. Put each referenced file before the file that names its record. `fastavro.schema.load_schema()` looks for a named record only in a file called `<namespace>.<Name>.avsc`, so it does not find the written files.
- **Avro IDL:** add an `import schema "<path>.avsc";` line for each referenced file.
- **Confluent Schema Registry:** register each referenced file first, and list it in the `references` of the schema that names its record.

##### Shared names

Two value objects that Protean built can have the same fully qualified name. An example is a fact event that holds a `Money` from each of two aggregates, where both classes have a [`@computed`](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#computed-fields) method. Protean names both copies `abc.MoneyValueObject`. When their fields are the same, the file defines the type once, and both fields refer to that definition. When their fields differ, the generator raises `ValueError`.

A value object that the domain registers can also share its name with one that Protean built and the domain does not register. A file that uses both defines the type itself, once, and does not refer to the file of the registered class. The generator raises `ValueError` when their fields differ.

##### Cycles

Value objects or entities that refer to each other form a cycle, such as two entities that hold each other as child entities. A JSON Schema `$ref` may form a cycle, so a JSON Schema file in a cycle refers to the other files as any other file does.

In Avro and Protobuf, each file of a cycle defines every record or message of the cycle, nested. `protoc` rejects files that import each other in a cycle. For a cycle of `X` and `Y`, `X.v1.avsc` defines `X` with a nested `Y`, and `Y.v1.avsc` defines `Y` with a nested `X`. A file outside the cycle names any member by its full name.

Load one file per cycle into an Avro parser, and skip the other files of that cycle. That one file defines every member, so it serves each file that names any member. With a Confluent Schema Registry, list that one file once in the `references` of a schema that names any member.

#### Protobuf names that end in `Entry`

`protoc` defines a hidden message for each `map` field, such as `LedgerEntry` for a field `ledger`. So a field that refers to a value object or entity whose name ends in `Entry` names it by its full name, with a leading dot. When a nested message has the name of a hidden message in the same message, its name gets a trailing underscore, such as `LedgerEntry_`.

#### Scalar types

The type of a field sets its type in each format. An `Enum` field has the type of the enum's values.

| Python type         | JSON Schema                                | Avro                                                                                                                 | Protobuf                     |
| ------------------- | ------------------------------------------ | -------------------------------------------------------------------------------------------------------------------- | ---------------------------- |
| `str`               | `string`                                   | `string`                                                                                                             | `string`                     |
| `int`               | `integer`                                  | `long`                                                                                                               | `int64`                      |
| `float`             | `number`                                   | `double`                                                                                                             | `double`                     |
| `bool`              | `boolean`                                  | `boolean`                                                                                                            | `bool`                       |
| `Decimal`           | `string` with a [pattern](#decimal-fields) | `bytes` with the `decimal` logical type when `precision` is positive and no smaller than `scale`, otherwise `string` | `string`                     |
| `date`              | `string`, format `date`                    | `int` with the `date` logical type                                                                                   | `string`                     |
| `datetime`          | `string`, format `date-time`               | `string`                                                                                                             | `.google.protobuf.Timestamp` |
| `time`, `timedelta` | `string`                                   | `string`                                                                                                             | `string`                     |
| `uuid.UUID`         | `string`, format `uuid`                    | `string` with the `uuid` logical type                                                                                | `string`                     |
| `bytes`             | `string`, content encoding `base64`        | `string`                                                                                                             | `bytes`                      |

A list item, a set item and a `dict` value take the same types, except that a `Decimal` there is a `string` in Avro. A set is an array with `uniqueItems` in JSON Schema, an `array` in Avro and a `repeated` field in Protobuf.

`to_dict()` writes a `date` or `datetime` as an ISO 8601 string. A JSON Schema validator refuses a malformed UUID, date or datetime string only when it checks formats.

A field that an element inherits from a Pydantic model outside Protean can hold items or values of more than one type, such as `dict[str, int | str]`. Its JSON Schema lists each type under `anyOf`.

The `id` that Protean adds takes the type that the domain's [`identity_type`](https://docs.proteanhq.com/dev/reference/configuration/#identity_type) gives. An identifier of an aggregate, an entity or a projection that holds generated UUID text and declares no `max_length` has `maxLength` 36 in JSON Schema.

An Avro `long` and a Protobuf `int64` hold 64 bits. With the `identity_type` `integer` and the `identity_strategy` `uuid`, a generated identifier has up to 128 bits and does not encode in either format. Use an identity function that returns integers of at most 64 bits.

#### Optional fields

A field accepts `null` in the generated schemas when the IR marks it `nullable`, or when its IR kind is `reference`, such as the link that Protean adds to a child entity. That link holds `None` until the entity is attached to its parent. Every other field refuses `null`, including a field with a default such as `count: int = 0`, a list of child entities and a list with a `default_factory`.

JSON Schema writes a field that accepts `None` with the `anyOf` pattern:

```
{
  "total": {
    "anyOf": [
      { "type": "number", "minimum": 0.0 },
      { "type": "null" }
    ]
  }
}
```

The `required` list holds the identifier and each field that the IR marks as required. The IR does not mark a field of the kind `reference`, so the list leaves out the link of a child entity. A required field that accepts `None`, such as `maybe: str | None` with no default, is in the list and uses the `anyOf` pattern.

In Protobuf, a field that accepts `None` takes the `optional` label, unless it is a list, set or `dict`. A reader can then tell `None` from an empty string or a zero. A list or set field takes `repeated` and a `dict` field is a `map`, and proto3 allows `optional` on neither. So `None` and an empty collection encode the same.

Avro writes these types and defaults:

| Field                                                   | Example                                         | Avro type     | Avro default        |
| ------------------------------------------------------- | ----------------------------------------------- | ------------- | ------------------- |
| Refuses `None`, with a static default                   | `count: int = 0`                                | `<type>`      | The field's default |
| Refuses `None`, with no static default                  | `tags: list[str] = field(default_factory=list)` | `<type>`      | None                |
| Accepts `None`, with a static default other than `None` | \`odd: str                                      | None = "a"\`  | `[<type>, "null"]`  |
| Accepts `None`, with no other static default            | \`note: str                                     | None = None\` | `["null", <type>]`  |
| Required, and accepts `None`                            | \`maybe: str                                    | None\`        | `["null", <type>]`  |

Avro requires the default of a union to match its first type, so the default sets the order. An Avro reader cannot fill a field that has no default when the data lacks it. The value of a `default_factory` is not static. Neither is the generated value of an `auto()` or `timestamp()` field.

A static default that the field's Avro type cannot hold counts as no static default. The default of a value object counts only when the Avro type of each value inside it can hold that value. The value of a field that accepts `None` must match the first type of that field's union. So `geo: Geo = Geo(lat=1.0)` counts as no static default, because `lat: float | None = None` is written as `["null", "double"]`. An item that accepts `None` follows the same rule. So the default of a value object whose `list[str | None]` attribute holds `["x"]` counts as no static default.

The Avro schema holds a `date` default as the number of days since 1970-01-01, and a `datetime` default as the ISO 8601 string in UTC that `to_dict()` writes.

An IR older than schema v0.5.0 does not record which fields accept `None`. From such an IR, `protean schema generate --ir` reads a field as one that accepts `None` when it is not required, is not an identifier and is not a list of child entities.

When the item type of a list or set is a union with `None`, the JSON Schema under `items` has the `null` branch. This is the JSON Schema of a `tags: list[str | None]` field:

```
{
  "tags": {
    "type": "array",
    "items": {
      "anyOf": [{ "type": "string" }, { "type": "null" }]
    },
    "minItems": 1
  }
}
```

A `dict` whose value type is a union with `None`, such as `dict[str, str | None]` or `dict[str, Address | None]`, gets the `null` branch under `additionalProperties`. The schema of a `list[str]`, a `dict[str, str]` or a `dict[str, Address]` has no such branch and rejects a `null` item or value.

When the item type of a list or set, or the value type of any `dict`, is a union with `None`, Avro writes it as `["null", <type>]`. A `dict` of scalar values, such as `dict[str, int | None]`, is included. This is the Avro type of a `tags: list[str | None]` field:

```
{ "type": "array", "items": ["null", "string"] }
```

Protobuf has no `None` element in a `repeated` field or a `map` value. Protobuf generation raises `ValueError` for such a field, and the message names the element and the field. Remove `None` from the item type to generate Protobuf schemas.

An item or value type also accepts `None` when it is a `Literal` that lists `None`, such as `list[Literal["a", None]]`, or an Enum with a `None` value. A field gets such a type from a Pydantic model that the element inherits, or from the `content_type` option of `List`. JSON Schema, Avro and Protobuf treat it as a union with `None`.

An IR older than schema v0.5.0 does not record which items and values accept `None`. From such an IR, `protean schema generate --ir` writes no `null` branch for them, and Protobuf generation does not raise this error.

An array schema has no `items` when Protean has no JSON Schema for the item type, such as a class whose serializer returns a `dict`. That array accepts any item, including `null`. An object schema has no `additionalProperties` when Protean has no JSON Schema for the value type, as with `dict[str, Any]`. That object accepts any value, including `null`.

#### Decimal fields

Protean writes a `Decimal` value as a string in a JSON payload, so a `Decimal` field becomes a string with a pattern that accepts decimal numbers. The field's `precision` and `scale`, when set, go into `x-precision` and `x-scale`:

```
{
  "price": {
    "type": "string",
    "pattern": "^-?(0|[1-9][0-9]*)(\\.[0-9]+)?([eE][+-]?[0-9]+)?$",
    "x-precision": 19,
    "x-scale": 4
  }
}
```

`minimum`, `maximum`, `exclusiveMinimum` and `exclusiveMaximum` apply only to numbers, so a `Decimal` field's `min_value`, `max_value`, `greater_than` and `less_than` are not written. A numeric `default` is written as a string, for example `"0"`.

A `list[Price]` with `type Price = Annotated[Decimal, field(precision=5, scale=2)]` gets the item type `Decimal` in its IR entry. The entry also names the shared type, and the IR lists the precision and scale there. No generated contract carries the two values for a list item. Protean checks both on each item. A fact event does not copy a `Decimal` field's precision and scale from its aggregate, so its schema has no `x-precision` or `x-scale` for that field.

______________________________________________________________________

## Error handling

| Condition                                                                                                                                                               | Behavior                                                                                                      |
| ----------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| Neither `--domain` nor `--ir` provided                                                                                                                                  | Aborts with error message                                                                                     |
| Both `--domain` and `--ir` provided                                                                                                                                     | Aborts with "mutually exclusive" error                                                                        |
| Invalid domain path                                                                                                                                                     | Aborts with "Error loading Protean domain"                                                                    |
| IR file not found or invalid JSON                                                                                                                                       | Aborts with descriptive error                                                                                 |
| One schema would define two value objects with the same fully qualified name and different fields, and Protean built one of them from an entity or another value object | Fails with a `ValueError` that names the element and the shared name. The files of the last run stay in place |
| Element not found (for `show`)                                                                                                                                          | Lists all available elements and aborts                                                                       |

When the domain fails to load, `generate`, `show` and `render` write the error to stderr, leave stdout empty and exit 1. `generate` and `show` do the same when the file given to `--ir` fails to load.

______________________________________________________________________

## Domain discovery

The `--domain` option uses the same domain discovery mechanism as other Protean commands. See [Domain Discovery](https://docs.proteanhq.com/dev/reference/cli/project/discovery/index.md) for the full resolution logic.
