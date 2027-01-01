from protean import Aggregate, Domain, Event, Subscriber
from protean.fields import auto
from protean.utils.globals import current_domain

domain = Domain(name="Catalogue")
domain.config["message_processing"] = "sync"


# --8<-- [start:model]
type ProductId = str


class Product(Aggregate):
    product_id: ProductId = auto(identifier=True)
    name: str | None = None


class ProductBecameUnavailable(Event, part_of=Product):
    product_id: ProductId
    reason: str


# --8<-- [end:model]


# --8<-- [start:subscriber]
class ExternalInventorySubscriber(Subscriber, stream="inventory-external"):
    def __call__(self, payload: dict) -> None:
        event_type = payload.get("type")

        if event_type == "StockDepleted":
            repo = current_domain.repository_for(Product)
            product = repo.get(payload["sku"])

            product.raise_(
                ProductBecameUnavailable(
                    product_id=product.product_id,
                    reason="external_stock_depleted",
                )
            )
            repo.add(product)


# --8<-- [end:subscriber]

domain.init()
