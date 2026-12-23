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

**Formats.** `--format avro` emits Avro `{name}.v{version}.avsc` records (null-first unions for optionals, so optional fields default to `null`; `date`/`timestamp-millis` logical types, `String` identity fields as a plain `string`, the `uuid` logical type for a `uuid.UUID` field, and the `decimal` logical type for a `Decimal` field that sets a positive `precision` no smaller than its `scale`; a `Dict` of scalar values is a map of the value's Avro type; a value object or entity is named by fullname, so a reader loads its file first, except inside a cycle of elements that refer to each other, where each file nests every record of the cycle). `--format protobuf` emits proto3 `{name}.v{version}.proto` messages with `optional`/`repeated` labels, `.google.protobuf.Timestamp` for dates, `string` for a `Decimal` field, `bytes` for a `bytes` field, and a map of the value's Protobuf type for a `Dict` of scalar values. Protean assigns field numbers deterministically in sorted field-name order, so re-generating an *unchanged* schema is byte-identical. Adding or removing a field can move the numbers of the fields that sort after it. Renaming a field can move its own number and the numbers of the fields between its old and new name. Within one `__version__`, `protean ir diff` reports a change that moves an event's own field number as breaking (`field_number_changed`). It does not check events the framework generates, such as fact events, the nested messages of value objects an event holds, or other elements, so their numbers can move when their fields change. The Avro and Protobuf formats are compiler backends for schema *emission*, and runtime binary encode/decode is out of scope. Protean does not carry field-level constraints (choices/enums, min/max) into either format.

**Protobuf imports.** Each value object and entity is defined once, in its own file. A file that uses one imports that file by its path under `schemas/` and names the type by its full name with a leading dot, such as `.shared.kernel.Money`. The leading dot tells `protoc` to resolve the name from the root package. Compile the files with `-I <output>/schemas`, for example `protoc -I .protean/schemas --descriptor_set_out=out.pb $(find .protean/schemas -name '*.proto')`. A value object that belongs to no aggregate cluster, such as one with no `part_of` that only projections use, is written to `schemas/value_objects/`, and a file that uses it imports it from there. Value objects or entities that refer to each other, such as entities that hold each other through `HasOne` or `HasMany`, would import each other in a cycle, which `protoc` rejects, so each is defined as a nested message inside the file that uses it.

The command fails with an error when two elements would be written to the same file, for example two value objects with the same class name in one cluster, or two value objects with the same class name that belong to no cluster.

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

Generated schemas follow JSON Schema Draft 2020-12 with `x-protean-*` extension fields for domain metadata. See the [Schema Generation guide](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-generation/index.md) for the full schema structure reference, including extension fields, nested `$defs`/`$ref` resolution, and optional field handling. A JSON Schema file that `protean schema generate` writes refers to another element's file by a relative `$ref`, as [References between written files](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-generation/#references-between-written-files) shows.

______________________________________________________________________

## Error handling

| Condition                              | Behavior                                   |
| -------------------------------------- | ------------------------------------------ |
| Neither `--domain` nor `--ir` provided | Aborts with error message                  |
| Both `--domain` and `--ir` provided    | Aborts with "mutually exclusive" error     |
| Invalid domain path                    | Aborts with "Error loading Protean domain" |
| IR file not found or invalid JSON      | Aborts with descriptive error              |
| Element not found (for `show`)         | Lists all available elements and aborts    |

______________________________________________________________________

## Domain discovery

The `--domain` option uses the same domain discovery mechanism as other Protean commands. See [Domain Discovery](https://docs.proteanhq.com/dev/reference/cli/project/discovery/index.md) for the full resolution logic.
