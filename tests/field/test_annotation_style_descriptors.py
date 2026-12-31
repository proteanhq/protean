"""The association a child annotation declares must move into ``vars(cls)``.

The descriptor protocol breaks when such a field stays only in ``__annotations__``.
"""

from protean import Aggregate, Entity
from protean.fields import field
from protean.fields.association import Association
from protean.utils.reflection import (
    declared_fields,
)


class Address(Entity, part_of="Order"):
    street: str = field(max_length=100)
    city: str | None = field(max_length=50, default=None)


class ShippingInfo(Entity, part_of="OrderWithShipping"):
    method: str = field(max_length=30)


class Order(Aggregate):
    name: str = field(max_length=50)
    items: list[Address] = field(default_factory=list)


class OrderWithShipping(Aggregate):
    name: str = field(max_length=50)
    shipping: ShippingInfo | None = None


class TestAnnotationStyleHasManyOnAggregate:
    def test_annotation_style_has_many_instantiation(self, test_domain):
        test_domain.register(Order)
        test_domain.register(Address)
        test_domain.init(traverse=False)

        addr = Address(street="123 Main St", city="NY")
        order = Order(name="Order1", items=[addr])

        assert len(order.items) == 1
        assert order.items[0].street == "123 Main St"

    def test_annotation_style_has_many_appends_a_child(self, test_domain):
        test_domain.register(Order)
        test_domain.register(Address)
        test_domain.init(traverse=False)

        order = Order(name="Order1")
        item = Address(street="123 Main St")
        order.items.append(item)

        assert order.items == [item]
        assert item._root is order

    def test_annotation_style_has_many_in_declared_fields(self, test_domain):
        test_domain.register(Order)
        test_domain.register(Address)
        test_domain.init(traverse=False)

        df = declared_fields(Order)
        assert "items" in df
        assert isinstance(df["items"], Association)


class TestAnnotationStyleHasOneOnAggregate:
    def test_annotation_style_has_one_instantiation(self, test_domain):
        test_domain.register(OrderWithShipping)
        test_domain.register(ShippingInfo)
        test_domain.init(traverse=False)

        shipping = ShippingInfo(method="Express")
        order = OrderWithShipping(name="Order1", shipping=shipping)

        assert order.shipping is not None
        assert order.shipping.method == "Express"

    def test_annotation_style_has_one_in_declared_fields(self, test_domain):
        test_domain.register(OrderWithShipping)
        test_domain.register(ShippingInfo)
        test_domain.init(traverse=False)

        df = declared_fields(OrderWithShipping)
        assert "shipping" in df
        assert isinstance(df["shipping"], Association)
