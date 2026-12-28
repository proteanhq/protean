# Evolving events over time

Events are **immutable once stored** (only a deliberate operator migration rewrites them), but the code that reads them keeps changing. A field gets renamed, a new attribute is added, an old event is retired. Months later your service still has to decode events written by last year's code, and a downstream consumer still expects last year's shape.

Protean gives you the tools to evolve an event safely from `v1` to `vN` without breaking the events already on disk or the consumers already running. We follow **one running example** through the whole lifecycle, an `OrderPlaced` event that changes in two rounds, and show the Protean tool for each change. Everything here is real output from the domain shown; you can follow along without writing a line of code.

## The example: an `OrderPlaced` that grows up

Here is where we start, `OrderPlaced` at its original, implicit **version 1**:

```
from protean import Aggregate, Domain, Event
from protean.fields import Identifier, Integer, String

domain = Domain(name="Ordering")


class Order(Aggregate):
    order_id = Identifier(identifier=True)


class OrderPlaced(Event, part_of=Order):
    order_id = Identifier(identifier=True)
    amount = Integer(required=True)
    customer_name = String(required=True)
```

Over the rest of this guide we evolve it to version 3. Here is the version-3 event. The sections below explain each change and add the upcasters that make it work:

```
from protean import Aggregate, Domain, Event, EventHandler, Upcaster
from protean.fields import DateTime, Identifier, Integer, String
from protean.utils.mixins import handle

domain = Domain(name="Ordering")


class Order(Aggregate):
    order_id = Identifier(identifier=True)


class OrderPlaced(Event, part_of=Order):
    __version__ = 3
    order_id = Identifier(identifier=True)
    amount = Integer(required=True)
    customer = String(required=True, renamed_from=["customer_name"])
    currency = String(default="USD")
    placed_at = DateTime()
```

## Add a field with a default (a backward-compatible change)

The safest change is adding a field that carries a **default**. Protean still decodes old events written without the field and supplies the default as its value. We add a `currency`:

```
# fragment
currency = String(default="USD")
```

In Protean, a field with a default is **optional**: Protean uses the default when the field is absent. Protean writes the default `"USD"` in the generated JSON Schema and the generated Avro schema. The field refuses `None`, so its type in both schemas is a plain `string`.

Under a schema registry's rules, adding `currency` is **fully compatible**. A new-schema reader takes the default from the Avro schema for old data, and an old-schema reader ignores the added field. A field that refuses `None` and has a callable default or a `default_factory` gets no default in its Avro schema. Protean still decodes old events without that field, but `ir diff` does not rate adding it as `BACKWARD`, unless an [upcaster](#bump-the-version-and-write-upcasters) covers a version bump of the event. The CLI reference lists [which fields get an Avro default](https://docs.proteanhq.com/dev/reference/cli/schema/#optional-fields).

Schema compatibility vs. Protean's runtime

"An old reader ignores the added field" is a property of the *emitted schema*. The emitted schema is what a Kafka/registry consumer sees and what the compatibility verdict below measures. Protean's own runtime deserialization is **strict** by default (`extra="forbid"`): it raises an error when a stored payload carries a field the current class does not know, unless you opt into [lenient mode](#read-legacy-payloads-leniently). A field you *added* is part of the current schema, so it decodes fine.

Rule of thumb

Adding a field that **accepts `None`** and is not required, or a field with a **static default**, keeps old data readable. Adding a **required field with no default** breaks readers of old data. They have no value to supply. Prefer a static default. On an event, an added field that does not sort last by name moves the Protobuf numbers of the fields after it. `ir diff` reports that as breaking unless you bump `__version__` and register an upcaster (see [Bump the version](#bump-the-version-and-write-upcasters)).

## Rename a field with `renamed_from`

A plain rename breaks compatibility in both directions, because it looks like "remove the old field, add a new one". Declare the rename instead, with `renamed_from`, and Protean treats it as a rename:

```
# fragment
customer = String(required=True, renamed_from=["customer_name"])
```

`renamed_from` does two things:

- **At read time**, Protean resolves a stored `customer_name` into `customer`, so old payloads deserialize into the new field.
- **In the emitted Avro schema**, the field carries an `aliases` entry, so an external consumer (Kafka, a schema registry) reading with the new schema also resolves the old name on the wire, outside Protean.

The compatibility checker reads `renamed_from` and reports a **rename**, not a remove-plus-add (more on that [below](#check-compatibility-protean-ir-diff)).

This rule covers the fields of events and commands. A saved aggregate, entity or projection is read by its stored names. When you rename a field that has a column there, keep the old column with a database model or the field's `referenced_as`, or rename the column in a database migration. See [Rename a field of a saved aggregate, entity or projection](https://docs.proteanhq.com/dev/guides/compatibility-checking/#rename-a-field-of-a-saved-aggregate-entity-or-projection).

## Bump the version and write upcasters

A rename is handled by `renamed_from` alone, shown above, with no version bump, as long as it moves no Protobuf field number. A rename that does move one also needs a version bump and an upcaster, as the [`field_number_changed` rule](https://docs.proteanhq.com/dev/reference/compatibility/#breaking-change-rules) states.

Weak schema cannot express some structural changes (a newly required field, a type change, a field split). For those changes, bump the version so that an upcaster transforms stored events on read. Set `__version__` and register an **upcaster** for each hop. An upcaster can only supply a value it computes from the old payload; a newly required field with no such value needs a new event type. An upcaster transforms the *stored payload* on read, in memory, from one version to the next, and leaves the stored event unchanged. Protean chains upcasters: it converts a `v1` payload step by step to the current `v3` before your handler receives it.

The running example bumps `OrderPlaced` to show this chaining. Its rename and defaulted fields would load under weak schema without a bump. The bump to v2 is still required: `currency` and `customer` sort before `order_id`, so two Protobuf field numbers move. `customer` takes number 3 where `customer_name` had 2, and `order_id` moves from 3 to 4. `ir diff` reports that as breaking without a bump. The v2 to v3 change adds `placed_at`, which sorts last and moves no number, so that bump only illustrates the mechanism.

```
class OrderPlacedV1toV2(Upcaster, event_type=OrderPlaced, from_version=1, to_version=2):
    def upcast(self, data: dict) -> dict:
        data["customer"] = data.pop("customer_name")
        data.setdefault("currency", "USD")
        return data


class OrderPlacedV2toV3(Upcaster, event_type=OrderPlaced, from_version=2, to_version=3):
    def upcast(self, data: dict) -> dict:
        data.setdefault("placed_at", None)
        return data
```

Protean validates the upcaster chain at `domain.init()`. A *broken* chain (a cycle, a duplicate edge, or a chain that does not end at the current version) raises `ConfigurationError` immediately. If you bump `__version__` and register no upcasters, or the chain that reaches the current version leaves out an older one, `domain.init()` still succeeds. `protean check` reports an `UPCASTER_GAP` warning, so you catch the gap before a stored payload at that version fails to read in production. See [Version gaps](https://docs.proteanhq.com/dev/guides/consume-state/event-upcasting/#version-gaps-protean-check) for when a gap is valid.

Note

A snapshot does not go through upcasters. See [Snapshots and schema changes](https://docs.proteanhq.com/dev/guides/change-state/snapshots/#snapshots-and-schema-changes).

## Deprecate and supersede an old event

Sometimes an event is replaced wholesale rather than versioned. Mark it `deprecated` and point `superseded_by` at its replacement:

```
class OrderCreated(
    Event,
    part_of=Order,
    deprecated={"since": "0.16", "removal": "0.19"},
    superseded_by="OrderPlaced",
):
    order_id = Identifier(identifier=True)
```

When code raises a deprecated event, Protean emits a `ProteanDeprecationWarning` at runtime that names the replacement, so callers still producing the old event find out. The [deprecation lifecycle](https://docs.proteanhq.com/dev/reference/compatibility/#deprecation-lifecycle) states how often the warning fires and which `protean check` diagnostic reports the event. The IR and the event catalog also carry the deprecation metadata, and the compatibility checker's deprecation-aware removal rules read it.

## Read legacy payloads leniently

By default Protean is **strict**: it raises a `DeserializationError` on a stored payload that carries a field the current event class no longer has. That is the right default, because a silent field drop hides typos. To deliberately read old payloads with fields you have since removed, opt into lenient deserialization. It ignores unknown fields and records what it dropped in event metadata for observability.

Turn it on for the whole domain via the `lenient_deserialization` config key in `domain.toml`:

```
lenient_deserialization = true
```

…or per event, which overrides the config either way:

```
from protean import Aggregate, Domain, Event
from protean.fields import Identifier, Integer

domain = Domain(name="Ordering")


class Order(Aggregate):
    order_id = Identifier(identifier=True)


class OrderPlaced(Event, part_of=Order, lenient=True):
    order_id = Identifier(identifier=True)
    amount = Integer(required=True)
```

Use lenience only on the read path for genuinely legacy data. For *structural* evolution, an upcaster is the precise tool.

## See the whole picture: `protean events catalog`

Once a domain has events at different versions, some deprecated, some with upcaster chains, it helps to see them all at once. `protean events catalog` lists every event with its version, deprecation and supersession status, upcaster chain, and consumers, sourced from the IR, so it needs no running event store:

```
$ protean events catalog --domain ordering
                                            Event Catalog
┏━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━┳━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━┓
┃ Event        ┃ Type                     ┃ Ver ┃ Deprecated               ┃ Superseded By ┃ Upcasters ┃ Consumers          ┃
┡━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━╇━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━┩
│ OrderCreated │ Ordering.OrderCreated.v1 │   1 │ since 0.16, removal 0.19 │ OrderPlaced   │ -         │ -                  │
│ OrderPlaced  │ Ordering.OrderPlaced.v3  │   3 │ -                        │ -             │ v1→v2→v3  │ OrderNotifications │
└──────────────┴──────────────────────────┴─────┴──────────────────────────┴───────────────┴───────────┴────────────────────┘

2 event(s)
```

Add `--json` for a machine-readable dump (per-event version, upcasters, consumers, and full fields including `renamed_from`) suitable for tooling. See the [`protean events catalog` reference](https://docs.proteanhq.com/dev/reference/cli/data/events/index.md).

## Emit schemas for a registry: `protean schema generate`

To publish contracts to an external registry, generate schemas from the IR. `--format all` emits JSON Schema, Avro, and Protobuf side by side:

```
$ protean schema generate --domain ordering --format all
```

The Avro schema shows how the evolution appears on the wire. The `aliases` entry on the renamed `customer` field makes the rename backward-readable by an external Avro consumer:

OrderPlaced.v3.avsc

```
{
  "fields": [
    { "name": "amount", "type": "long" },
    { "default": "USD", "name": "currency", "type": "string" },
    {
      "aliases": ["customer_name"],
      "name": "customer",
      "type": "string"
    },
    { "name": "order_id", "type": "string" },
    {
      "default": null,
      "name": "placed_at",
      "type": ["null", "string"]
    }
  ],
  "name": "OrderPlaced",
  "namespace": "ordering",
  "type": "record"
}
```

The Protobuf schema for the same event:

OrderPlaced.v3.proto

```
syntax = "proto3";
package ordering;
import "google/protobuf/timestamp.proto";

message OrderPlaced {
  int64 amount = 1;
  string currency = 2;
  string customer = 3;
  string order_id = 4;
  optional .google.protobuf.Timestamp placed_at = 5;
}
```

The JSON Schema carries the same default for `currency`, and the field's maximum length:

OrderPlaced.v3.json (excerpt)

```
"currency": {
  "default": "USD",
  "maxLength": 255,
  "type": "string"
}
```

The CLI reference describes the [output tree](https://docs.proteanhq.com/dev/reference/cli/schema/#protean-schema-generate) and the [schema format](https://docs.proteanhq.com/dev/reference/cli/schema/#schema-format).

## Check compatibility: `protean ir diff`

Finally, gate the change in CI. `protean ir diff` compares two IR snapshots: your committed baseline and the current domain. Beside the list of changes, it prints an [Avro compatibility verdict](https://docs.proteanhq.com/dev/reference/cli/ir/#protean-ir-diff):

```
$ protean ir diff --left baseline.json --right current.json
...
Avro compatibility: BACKWARD
  breaks FORWARD: Field 'customer_name' renamed to 'customer' in EVENT 'ordering.OrderPlaced'
  breaks FORWARD: Type string changed for 'ordering.OrderPlaced': 'Ordering.OrderPlaced.v1' → 'Ordering.OrderPlaced.v3'
```

The verdict here is `BACKWARD`. The Avro `aliases` entry resolves the renamed field, and the Avro schema writes a default for each added field. `FORWARD` breaks because a consumer still on the old schema knows neither the `customer` name nor the `v3` type string. The CLI reference defines [each verdict](https://docs.proteanhq.com/dev/reference/cli/ir/#protean-ir-diff). See the [Compatibility Checking guide](https://docs.proteanhq.com/dev/guides/compatibility-checking/index.md) to wire this into pre-commit hooks and CI.

## Putting it together

The [decision guide](https://docs.proteanhq.com/dev/patterns/event-versioning-and-evolution/#decision-guide) lists which mechanism fits which change.

**Declare** your evolution (`renamed_from`, `__version__`, `deprecated`, upcasters) so the diff does not have to infer it. Then let `events catalog`, `schema generate`, and `ir diff` show you (and your registry, and your CI) exactly what changed and whether it is safe.

See also

- [Event Upcasting](https://docs.proteanhq.com/dev/guides/consume-state/event-upcasting/index.md): The upcaster mechanism in depth.
- [Compatibility Checking](https://docs.proteanhq.com/dev/guides/compatibility-checking/index.md): Pre-commit hooks, CI gating, strictness.
- [Schema Generation](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-generation/index.md): JSON / Avro / Protobuf output.
- [Event Versioning and Evolution](https://docs.proteanhq.com/dev/patterns/event-versioning-and-evolution/index.md): The *why*: strategies and trade-offs.
- [ADR-0040: The schema-evolution ladder](https://docs.proteanhq.com/dev/adr/0040-schema-evolution-ladder/index.md): Which mechanism for which change, and why.
- CLI reference: [`protean events catalog`](https://docs.proteanhq.com/dev/reference/cli/data/events/index.md), [`protean schema generate`](https://docs.proteanhq.com/dev/reference/cli/schema/index.md), [`protean ir diff`](https://docs.proteanhq.com/dev/reference/cli/ir/index.md).
