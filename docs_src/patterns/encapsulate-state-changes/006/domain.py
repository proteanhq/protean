# --8<-- [start:update_shipping_address]
from protean import Aggregate, Domain, ValueObject
from protean.exceptions import ValidationError
from protean.fields import Auto, String
from protean.fields import ValueObject as ValueObjectField

domain = Domain(name="EncapsulateStateChangesAddresses")


class ShippingAddress(ValueObject):
    street: String(required=True)
    city: String(required=True)
    state: String(required=True)
    postal_code: String(required=True)
    country: String(required=True)


class Order(Aggregate):
    order_id: Auto(identifier=True)
    status: String(default="draft")
    shipping_address = ValueObjectField(ShippingAddress)

    def update_shipping_address(self, new_address: ShippingAddress) -> None:
        if self.status != "draft":
            raise ValidationError(
                {"status": ["Cannot change address after order is placed"]}
            )
        self.shipping_address = new_address


# --8<-- [end:update_shipping_address]

domain.init()
