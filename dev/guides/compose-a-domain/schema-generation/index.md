# Schema Generation

Protean can generate standard [JSON Schema (Draft 2020-12)](https://json-schema.org/draft/2020-12) documents for all data-carrying domain elements: aggregates, entities, value objects, commands, events, and projections. `protean schema generate` writes JSON Schema by default, and Avro or Protobuf schemas with `--format`.

Generated schemas are useful for:

- **Contract testing**: Validate that payloads conform to expected shapes
- **Schema registries**: Publish schemas to Confluent Schema Registry, AWS Glue, or similar
- **OpenAPI integration**: JSON Schema Draft 2020-12 is natively supported by OpenAPI 3.1
- **Documentation**: Auto-generate API docs from schema definitions
- **Code generation**: Generate client SDKs in other languages from schemas

______________________________________________________________________

## Generating schemas

Use the `protean schema generate` command to produce JSON Schema files for every data-carrying element in your domain.

### From a live domain

```
protean schema generate --domain=my_app.domain
```

This loads the domain, builds the IR, and writes schemas to `.protean/schemas/`.

### From an IR file

```
protean schema generate --ir=domain-ir.json
```

If you already have a serialized IR (from `protean ir show`), you can generate schemas directly from it.

### Custom output directory

```
protean schema generate --domain=my_app.domain --output=build
```

### Other output formats

By default `protean schema generate` emits JSON Schema. Pass `--format` to emit other contract formats, `json`, `avro`, `protobuf`, or `all` (which writes JSON Schema, Avro, and Protobuf into one tree):

```
protean schema generate --domain=my_app.domain --format all
```

The Avro schema carries an `aliases` entry for any field declared with [`renamed_from`](https://docs.proteanhq.com/dev/reference/fields/arguments/#renamed_from), so an external Avro consumer resolves the old field name on the wire. See the [`protean schema` CLI reference](https://docs.proteanhq.com/dev/reference/cli/schema/index.md) for every flag, and [Evolving Events Over Time](https://docs.proteanhq.com/dev/guides/evolving-events/index.md) for how these formats fit the wider event-evolution workflow.

______________________________________________________________________

## Inspecting a single schema

Use `protean schema show` to print the JSON Schema for a specific element:

```
# By short name
protean schema show OrderPlaced --domain=my_app.domain

# By fully qualified name
protean schema show my_app.ordering.OrderPlaced --domain=my_app.domain

# Raw JSON for piping
protean schema show OrderPlaced --domain=my_app.domain --raw | jq .
```

If multiple elements share the same short name, the command lists all matching FQNs and asks you to disambiguate.

______________________________________________________________________

## Output structure

Schemas are organized by aggregate cluster. Projections go under `projections/`, and value objects that belong to no cluster, such as one only projections hold, go under `value_objects/`:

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

Filenames include the element version (`v1`, `v2`, etc.) for events and commands. Other element types default to `v1`.

______________________________________________________________________

## Schema structure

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

### Extension fields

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
| `x-protean-identity-field`   | Identity field name (aggregates only)                                                 |
| `x-protean-is-event-sourced` | `true` if the aggregate uses event sourcing                                           |
| `x-protean-indexes`          | The element's portable index declarations, present only when it declares indexes      |

### Nested structures

`protean schema show` and `generate_schemas` return one self-contained schema per element. Value objects and entities referenced by an aggregate, value objects referenced by a command or event, and value objects referenced by another value object in an aggregate's cluster, are resolved as `$defs` with `$ref` pointers. Each `$defs` key is the referenced element's fully qualified name:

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

A `Dict` field whose values are a value object, such as `Dict(value_type=ValueObject(Address))`, refers to the value object's `$defs` entry from `additionalProperties`:

```
{
  "address_book": {
    "type": "object",
    "additionalProperties": { "$ref": "#/$defs/my_app.ordering.Address" }
  }
}
```

A value object that a `Dict` field and a `ValueObject` field both use gets one `$defs` entry. The in-memory Avro schema writes the field as a `map` whose `values` is the `Address` record. The in-memory Protobuf schema writes a `map` whose value type is the `Address` message. An untyped `Dict()` stays a map of untyped values: `{"type": "object"}`, `{"type": "map", "values": "string"}` and `map<string, string>`. The Avro and Protobuf schemas write a `Dict` whose values are a scalar type as a map of that type's Avro or Protobuf type: `dict[str, int]` is `{"type": "map", "values": "long"}` in Avro and `map<string, int64>` in Protobuf.

A value object can hold another value object, in a `ValueObject` field, a field annotated with the value object class, or a typed `Dict` field. When the holder is in an aggregate's cluster, the nested value object gets its own `$defs` entry, and the holder's field refers to it:

```
# fragment
from protean.fields import ValueObject as ValueObjectField


class Geo(ValueObject):
    lat = Float()


class PriceBook(ValueObject):
    geo = ValueObjectField(Geo)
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

### References between written files

`protean schema generate` writes each value object and entity to its own file. Every other file that holds one refers to that file. In Avro and Protobuf, a file inside a cycle defines the other members of its cycle instead, as [Cycles](#cycles) describes. `protean schema show`, `generate_schemas` and `generate_avro_schemas` keep the self-contained form, with `$defs` and nested records.

A written JSON Schema file holds a `$ref` to the referenced file's path, relative to the referencing file:

```
{
  "properties": {
    "shipping_address": { "$ref": "../value_objects/ShippingAddress.v1.json" }
  }
}
```

JSON Schema 2020-12 resolves a relative `$ref` against the location of the file that holds it. A validator therefore needs every file of the tree, keyed by its location. With Python's `jsonschema`, load the tree into a `referencing.Registry`, as [Validating payloads](#validating-payloads) shows.

A written Avro file names the referenced record by its full name, `namespace.Name`, and leaves out its definition:

```
{ "name": "shipping_address", "type": "my_app.ordering.ShippingAddress" }
```

Avro has no import between files. A reader parses each referenced file before the file that names its record. These loaders take the files in that order:

- **fastavro:** `fastavro.schema.load_schema_ordered()` takes a list of paths. Put each referenced file before the file that names its record. `fastavro.schema.load_schema()` looks for a named record only in a file called `<namespace>.<Name>.avsc`, so it does not find the written files.
- **Avro IDL:** add an `import schema "<path>.avsc";` line for each referenced file.
- **Confluent Schema Registry:** register each referenced file first, and list it in the `references` of the schema that names its record.

#### Cycles

Value objects or entities that refer to each other form a cycle, such as two entities that hold each other through `HasOne` or `HasMany`. A JSON Schema `$ref` may form a cycle, so a JSON Schema file in a cycle refers to the other files as any other file does.

In Avro and Protobuf, each file of a cycle defines every record or message of the cycle, nested. `protoc` rejects files that import each other in a cycle. For a cycle of `X` and `Y`, `X.v1.avsc` defines `X` with a nested `Y`, and `Y.v1.avsc` defines `Y` with a nested `X`. A file outside the cycle names any member by its full name.

Load one file per cycle into an Avro parser, and skip the other files of that cycle. That one file defines every member, so it serves each file that names any member. With a Confluent Schema Registry, list that one file once in the `references` of a schema that names any member.

### Optional fields

Optional fields use the `anyOf` pattern with `null`:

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

### Decimal fields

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

A `List(content_type=Decimal(precision=5, scale=2))` records only the item type `Decimal`. The item's precision and scale are not in the IR, so no generated contract carries them, and Protean does not check them on list items either. A fact event copies only each field's type and default from its aggregate, so a `Decimal` field on a fact event records no precision or scale.

______________________________________________________________________

## Validating payloads

Generated schemas work with any JSON Schema validator. Take this ordering domain:

```
from protean import Aggregate, Domain, Event, ValueObject
from protean.fields import Float, Identifier, String
from protean.fields import ValueObject as ValueObjectField

domain = Domain(name="Ordering")


class ShippingAddress(ValueObject):
    street: String(max_length=255, required=True)
    city: String(max_length=100, required=True)


class Order(Aggregate):
    customer_name: String(max_length=100, required=True)
    total: Float(min_value=0.0)
    shipping_address: ValueObjectField(ShippingAddress, required=True)


class OrderPlaced(Event, part_of=Order):
    order_id: Identifier(required=True)
    customer_name: String(required=True)
    total: Float(required=True)


domain.init()
```

`protean schema generate` writes its files with `write_schemas`. You can call it from Python too:

```
from protean.ir.generators.schema_writer import write_schemas

write_schemas(domain.to_ir(), ".protean")
```

Then validate a payload against the `OrderPlaced` schema, for example with Python's `jsonschema` library:

```
import json

import jsonschema

with open(".protean/schemas/Order/events/OrderPlaced.v1.json") as f:
    schema = json.load(f)

payload = {
    "order_id": "order-123",
    "customer_name": "Alice",
    "total": 99.99,
}

jsonschema.validate(payload, schema)  # Passes
```

The `Order` schema refers to the `ShippingAddress` file. To validate an `Order` payload, load every written file into a `referencing.Registry` under its file URI. Then validate against a `$ref` to the `Order` file:

```
from pathlib import Path

from referencing import Registry, Resource

schemas = Path(".protean/schemas").resolve()
registry = Registry().with_resources(
    (path.as_uri(), Resource.from_contents(json.loads(path.read_text())))
    for path in schemas.rglob("*.json")
)
order_schema = {"$ref": (schemas / "Order/aggregates/Order.v1.json").as_uri()}

order = {
    "id": "order-123",
    "customer_name": "Alice",
    "shipping_address": {"street": "1 Main Street", "city": "Pune"},
}

jsonschema.validate(order, order_schema, registry=registry)  # Passes
```

______________________________________________________________________

## Design decisions

- **IR-first generation**: Schemas are built from IR field metadata, not Pydantic's `model_json_schema()`. See [ADR-0005](https://docs.proteanhq.com/dev/adr/0005-ir-first-schema-generation/index.md).
- **Standard JSON Schema with `x-` extensions**: Not a custom envelope. See [ADR-0006](https://docs.proteanhq.com/dev/adr/0006-standard-json-schema-with-x-extensions/index.md).
