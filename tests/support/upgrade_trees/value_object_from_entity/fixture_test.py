from protean import Domain, Entity
from protean.fields import HasMany, Integer, ValueObjectFromEntity


class OrderItem(Entity, part_of="Order"):
    quantity = Integer()


def test_the_command_takes_an_item(test_domain: Domain):
    @test_domain.aggregate
    class Order:
        items = HasMany(OrderItem)

    @test_domain.command(part_of=Order)
    class PlaceOrder:
        item = ValueObjectFromEntity(OrderItem)

    @test_domain.command(part_of=Order)
    class ChangeOrder:
        item = ValueObjectFromEntity(OrderItem, required=True)

    test_domain.register(OrderItem)
    test_domain.init(traverse=False)
    records = test_domain.registry.value_objects.values()
    assert [record.name for record in records] == ["OrderItemValueObject"]
    assert PlaceOrder().item is None
