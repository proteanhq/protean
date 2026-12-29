# --8<-- [start:update_shipping_address]
from protean import Aggregate, Domain, ValueObject
from protean.exceptions import ValidationError
from protean.fields import auto

domain = Domain(name="EncapsulateStateChangesAddresses")


class ShippingAddress(ValueObject):
    street: str
    city: str
    state: str
    postal_code: str
    country: str


class Order(Aggregate):
    order_id: str = auto(identifier=True)
    status: str = "draft"
    shipping_address: ShippingAddress | None = None

    def update_shipping_address(self, new_address: ShippingAddress) -> None:
        if self.status != "draft":
            raise ValidationError(
                {"status": ["Cannot change address after order is placed"]}
            )
        self.shipping_address = new_address


# --8<-- [end:update_shipping_address]

domain.init()
