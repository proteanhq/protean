# --8<-- [start:to-ir]
from protean import Aggregate, Command, CommandHandler, Domain, Event, handle
from protean.fields import auto, field

domain = Domain(name="Ecommerce")


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_name: str = field(max_length=100)
    total: float = field(min_value=0.0)

    def place_order(self):
        self.raise_(
            OrderPlaced(
                order_id=self.order_id,
                customer_name=self.customer_name,
                total=self.total,
            )
        )


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    customer_name: str
    total: float


class PlaceOrder(Command, part_of=Order):
    customer_name: str
    total: float


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def handle_place_order(self, command):
        order = Order(customer_name=command.customer_name, total=command.total)
        order.place_order()


domain.init()

ir = domain.to_ir()
# --8<-- [end:to-ir]

# --8<-- [start:print]
import json

print(json.dumps(ir, indent=2))
# --8<-- [end:print]

# --8<-- [start:write]
from pathlib import Path

Path("domain-ir.json").write_text(json.dumps(ir, indent=2, sort_keys=True))
# --8<-- [end:write]

# --8<-- [start:validate]
from jsonschema import validate

from protean.ir import load_schema

schema = load_schema()
validate(instance=ir, schema=schema)
# --8<-- [end:validate]
