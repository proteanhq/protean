"""A class statement with ``domain=`` registers the class itself."""

import pytest

from protean import Aggregate, Domain, Entity
from protean.exceptions import ConfigurationError
from protean.fields import field
from protean.fields.association import _HasMany

pytestmark = pytest.mark.no_test_domain


def test_a_class_statement_registers_the_class_in_its_domain():
    shop = Domain(name="Shop")

    class Order(Aggregate, domain=shop, stream_category="orders"):
        name: str | None = None

    shop.init(traverse=False)

    records = list(shop.registry.aggregates.values())
    assert len(records) == 1
    assert records[0].cls is Order
    assert Order.meta_.stream_category == "shop::orders"


def test_a_class_without_a_domain_registers_nowhere():
    shop = Domain(name="Shop")

    class Order(Aggregate):
        name: str | None = None

    assert shop.registry.aggregates == {}
    assert Order.meta_.abstract is False


def test_a_subclass_of_a_concrete_aggregate_registers_beside_its_parent():
    shop = Domain(name="Shop")

    class Order(Aggregate, domain=shop):
        name: str | None = None

    class Special(Order):
        code: str | None = None

    shop.init(traverse=False)

    registered = {record.cls for record in shop.registry.aggregates.values()}
    assert registered == {Order, Special}


def test_an_association_inherited_from_a_concrete_aggregate_names_the_parent():
    shop = Domain(name="Shop")

    class Order(Aggregate, domain=shop):
        items = _HasMany("LineItem")

    class LineItem(Entity, domain=shop, part_of=Order):
        sku: str | None = None

    class Special(Order):
        code: str | None = None

    with pytest.raises(ConfigurationError) as error:
        shop.init(traverse=False)

    message = str(error.value)
    assert "`Special` inherits it from the concrete `Order`" in message
    assert "abstract=True" in message


def test_an_unresolved_association_on_its_own_class_gives_no_inheritance_hint():
    shop = Domain(name="Shop")

    class Order(Aggregate, domain=shop):
        items: list["LineItem"] = field(default_factory=list)  # noqa: F821

    with pytest.raises(ConfigurationError) as error:
        shop.init(traverse=False)

    message = str(error.value)
    assert (
        "`Order.items` has a type annotation that names undefined `LineItem`" in message
    )
    assert "inherits it from" not in message
