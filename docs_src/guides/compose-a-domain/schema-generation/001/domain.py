# --8<-- [start:domain]
from protean import Aggregate, Domain, Event, ValueObject
from protean.fields import field

domain = Domain(name="Ordering")


class ShippingAddress(ValueObject):
    street: str = field(max_length=255)
    city: str = field(max_length=100)


class Order(Aggregate):
    customer_name: str = field(max_length=100)
    total: float | None = field(min_value=0.0, default=None)
    shipping_address: ShippingAddress


class OrderPlaced(Event, part_of=Order):
    order_id: str
    customer_name: str = field(max_length=255)
    total: float


domain.init()
# --8<-- [end:domain]

# --8<-- [start:generate]
from protean.ir.generators.schema_writer import write_schemas

write_schemas(domain.to_ir(), ".protean")
# --8<-- [end:generate]

# --8<-- [start:validate]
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
# --8<-- [end:validate]

# --8<-- [start:registry]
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
# --8<-- [end:registry]
