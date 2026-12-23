# Inspecting the IR

After you define and initialize a domain, Protean can generate its **Intermediate Representation (IR)**. The IR is a JSON document of the complete topology of your domain model: what elements exist, what shape they have, and how they connect.

The IR is useful for:

- **Reviewing** your domain structure at a glance
- **Diffing** changes between versions in source control
- **Feeding** downstream tools (documentation generators, diagram builders, contract validators)
- **Debugging** wiring issues (missing handlers, orphaned events)

______________________________________________________________________

## Generate the IR in code

Call `domain.to_ir()` on an initialized domain to get a Python dict:

```
from protean import Aggregate, Command, CommandHandler, Domain, Event, handle
from protean.fields import Float, Identifier, String

domain = Domain(name="Ecommerce")


class Order(Aggregate):
    customer_name: String(max_length=100, required=True)
    total: Float(min_value=0.0)

    def place_order(self):
        self.raise_(
            OrderPlaced(
                order_id=self.id,
                customer_name=self.customer_name,
                total=self.total,
            )
        )


class OrderPlaced(Event, part_of=Order):
    order_id: Identifier(required=True)
    customer_name: String(required=True)
    total: Float(required=True)


class PlaceOrder(Command, part_of=Order):
    customer_name: String(required=True)
    total: Float()


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def handle_place_order(self, command):
        order = Order(customer_name=command.customer_name, total=command.total)
        order.place_order()


domain.init()

ir = domain.to_ir()
```

The returned dict contains the full IR. You can serialize it to JSON:

```
import json

print(json.dumps(ir, indent=2))
```

Or write it to a file for version control:

```
from pathlib import Path

Path("domain-ir.json").write_text(json.dumps(ir, indent=2, sort_keys=True))
```

______________________________________________________________________

## Generate the IR from the CLI

The `protean ir show` command generates the IR without writing Python:

```
# Full JSON output
protean ir show --domain=my_app.domain

# Human-readable summary with element counts
protean ir show --domain=my_app.domain --format=summary
```

See the [CLI reference](https://docs.proteanhq.com/dev/reference/cli/ir/index.md) for all options.

______________________________________________________________________

## Top-level structure

Every IR document has the same shape:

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

| Section       | What it contains                                                                                                  |
| ------------- | ----------------------------------------------------------------------------------------------------------------- |
| `domain`      | Bounded context name and global config (identity strategy, processing mode)                                       |
| `contracts`   | Events marked `published=True`, the events other bounded contexts can rely on                                     |
| `clusters`    | Aggregate clusters, each aggregate with its entities, value objects, commands, events, handlers, and repositories |
| `projections` | Read-side projections with their projectors, queries, and query handlers                                          |
| `flows`       | Cross-aggregate elements: domain services, process managers, subscribers                                          |
| `elements`    | Flat index of all element types for quick lookup                                                                  |
| `diagnostics` | Warnings like unhandled events (informational, does not affect validity)                                          |

______________________________________________________________________

## Behavioral edges (`method_edges`)

Alongside its structure, the IR records what causes what. An element that owns methods can carry a `method_edges` map, keyed by method name. If the domain above is defined in `ecommerce/ordering.py`, the `Order` aggregate carries:

```
"method_edges": {
  "place_order": { "raises": ["ecommerce.ordering.OrderPlaced"] }
}
```

and `OrderCommandHandler` carries:

```
"method_edges": {
  "handle_place_order": {
    "invokes": [{ "element": "ecommerce.ordering.Order", "method": "place_order" }]
  }
}
```

- **`raises`** appears on aggregates and entities. It lists the events a method raises, derived by co-location: every event built in a method that also calls `raise_`. It can over-report (a method that builds two events and raises one records both) and under-report (an event built in a helper and raised through it is missed).
- **`invokes`** appears on command handlers, event handlers, projectors, and process managers. It lists the element methods a handler method calls, matched by name against the methods in scope. The match is receiver-blind: a name shared by more than one method in scope is skipped, so an edge can be missing. A unique name is recorded even when the real receiver is something else, so an edge can be wrong. A projector or process manager is scoped to aggregate and entity method names, so it rarely carries a real edge. A handler method's calls include the calls it reaches through two kinds of helper, at any depth: a function defined at the top level of the handler's own module, and a private method of the handler class called on `self`, such as `self._release(order)`. The edge is recorded under the calling handler method, and the private method also keeps its own key. A helper imported from another module is not followed. The [IR specification](https://docs.proteanhq.com/dev/concepts/internals/ir-specification/#method-edges) lists every other call the builder does not follow.

Both edges are read from the source as written, not proven, so treat them as a guide to the domain's behavior. A method with no edge is absent from the map. An element with no edged method carries no `method_edges` key.

______________________________________________________________________

## Determinism and diffing

The same domain always produces **byte-identical** IR JSON (excluding the `generated_at` timestamp). Keys are sorted alphabetically at every level, and optional attributes with default values are omitted. Lists are sorted, except the `enrichers` lists and each field's `validators` list. These keep the order the code declares, because enrichers and validators run in that order. Domain traversal loads modules in name order, so enrichers registered by traversed modules appear in the same order on every machine.

Because the output is byte-identical, you can safely commit the IR to source control and diff it across versions. The `checksum` field (SHA-256 of the canonical JSON) provides a quick staleness check. If the checksum hasn't changed, the domain structure hasn't changed.

See the [Compatibility Checking](https://docs.proteanhq.com/dev/guides/compatibility-checking/index.md) guide for how to use IR diffing, pre-commit hooks, and CI integration to detect breaking changes automatically.

______________________________________________________________________

## The `$schema` URI

The `$schema` field names the schema version and the URL it is published at, `https://docs.proteanhq.com/assets/ir/v0.5.0/schema.json`. The same JSON Schema ships with the Protean package at `protean.ir.SCHEMA_PATH`, so validation needs no network access.

IR files written by earlier releases carry `https://protean.dev/ir/v0.3.0/schema.json`. `protean ir check` and `protean ir diff` ignore `$schema`, so the old URL alone does not make a baseline stale or show up as a change. The baseline gets the new URL the next time you regenerate it.

To validate an IR document programmatically:

```
from jsonschema import validate

from protean.ir import load_schema

schema = load_schema()
validate(instance=ir, schema=schema)
```

______________________________________________________________________

## Compatibility contract for tool authors

To keep a tool that reads IR documents forward compatible, follow these rules:

**Ignore unknown keys.** Every object in the IR may gain new keys in future minor versions. Your tool must skip keys it does not recognize rather than failing. This is the single most important rule for IR consumers.

**Do not rely on key ordering.** Keys are sorted for determinism, but your code should not depend on iteration order for correctness.

**Provide defaults for missing optional keys.** Optional attributes (like `description` on elements or `via` on association fields) may be absent. Treat missing keys as their default value.

**Check `ir_version`.** Reject documents whose major version is higher than what your tool supports. Minor version increases are always backward compatible. New keys may appear, but existing keys retain their meaning.

See the [IR specification](https://docs.proteanhq.com/dev/concepts/internals/ir-specification/index.md) for the full compatibility contract, field reference, and design decisions.

______________________________________________________________________

## From IR to JSON Schema

Once you have an IR document, you can generate **JSON Schema (Draft 2020-12)** files for every data-carrying element, aggregates, entities, value objects, commands, events, and projections. This is useful for contract validation, documentation, and integration with external tools.

See the [Schema Generation guide](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-generation/index.md) for details, or use the CLI directly:

```
protean schema generate --domain=my_app.domain
protean schema show OrderPlaced --domain=my_app.domain
```
