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

## Optional fields

A generated schema accepts `null` for these fields:

- A field that accepts `None`, such as `note: str | None = None`.
- A `Reference` field, which holds `None` until its entity is attached.

Every other field refuses `null`. `count: int = 0` and a `HasMany` field are two examples.

Building an object with `None` in such a field raises `ValidationError`. An event-sourced aggregate built with `_create_new()` does not get its field defaults. If no `@apply` method sets `count`, it holds `None`, and the aggregate's `to_dict()` output does not match its schema. Set each field that has a default in the `@apply` method of the first event.

The item type of a list or set, and the value type of a `Dict`, can be a union with `None`, as in `tags: list[str | None]`:

- JSON Schema accepts `null` for such an item or value.
- Avro writes the item or value type as `["null", <type>]`.
- Protobuf generation raises `ValueError`, because Protobuf cannot carry a `None` item. The message names the element and the field. Remove `| None` from the item type to generate Protobuf schemas.

The CLI reference shows [how each format writes these fields](https://docs.proteanhq.com/dev/reference/cli/schema/#optional-fields) and which default the Avro schema holds.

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

The CLI reference shows the [output tree](https://docs.proteanhq.com/dev/reference/cli/schema/#protean-schema-generate) and how the command names each file.

______________________________________________________________________

## References between written files

The CLI reference describes the [schema format](https://docs.proteanhq.com/dev/reference/cli/schema/#schema-format), including how one written file [refers to another](https://docs.proteanhq.com/dev/reference/cli/schema/#references-between-written-files).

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
