from protean.fields import String


def test_registers_each_class(test_domain):
    @test_domain.aggregate
    class Order:
        name = String()

    @test_domain.entity(part_of=Order)
    class LineItem:
        sku = String()

    @test_domain.aggregate
    class Customer:
        name = String()

    @test_domain.aggregate
    class Member(Customer):
        tier = String()

    test_domain.init(traverse=False)

    registry = test_domain.registry
    aggregates = {record.cls for record in registry.aggregates.values()}
    entities = {record.cls for record in registry.entities.values()}
    assert aggregates == {Order, Customer, Member}
    assert entities == {LineItem}
