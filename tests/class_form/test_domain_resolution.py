"""A class statement takes its domain from ``domain=``, a base or ``part_of``."""

import pytest

from protean import (
    Aggregate,
    DatabaseModel,
    Domain,
    DomainService,
    Entity,
    Event,
    Projection,
    Projector,
    Upcaster,
)
from protean.exceptions import ConfigurationError, IncorrectUsageError
from protean.fields import auto, field
from protean.utils.class_form import CLASS_DOMAIN

pytestmark = pytest.mark.no_test_domain


class RegisteredOrder(Aggregate):
    name: str | None = None


def test_a_class_takes_the_domain_of_its_part_of_class():
    shop = Domain(name="Shop")

    class Order(Aggregate, domain=shop):
        items: list["LineItem"] = field(default_factory=list)

    class LineItem(Entity, part_of=Order):
        sku: str | None = None

    shop.init(traverse=False)

    assert [record.cls for record in shop.registry.entities.values()] == [LineItem]


def test_a_class_takes_the_domain_of_its_base():
    shop = Domain(name="Shop")

    class Order(Aggregate, domain=shop):
        name: str | None = None

    class Special(Order):
        code: str | None = None

    assert Special in {record.cls for record in shop.registry.aggregates.values()}


def test_domain_and_part_of_naming_different_domains_raise():
    shop = Domain(name="Shop")
    billing = Domain(name="Billing")

    class Order(Aggregate, domain=shop):
        items: list["LineItem"] = field(default_factory=list)

    with pytest.raises(IncorrectUsageError) as error:

        class LineItem(Entity, domain=billing, part_of=Order):
            sku: str | None = None

    message = str(error.value)
    assert "`Billing` from `domain=`" in message
    assert "`Shop` from its `part_of` class `Order`" in message


def test_domain_and_a_base_naming_different_domains_raise():
    shop = Domain(name="Shop")
    billing = Domain(name="Billing")

    class Order(Aggregate, domain=shop):
        name: str | None = None

    with pytest.raises(IncorrectUsageError) as error:

        class Special(Order, domain=billing):
            code: str | None = None

    message = str(error.value)
    assert "`Billing` from `domain=`" in message
    assert "`Shop` from its base class `Order`" in message


def test_a_base_and_part_of_naming_different_domains_raise():
    shop = Domain(name="Shop")
    billing = Domain(name="Billing")

    class Order(Aggregate, domain=shop):
        name: str | None = None

    class Placed(Event, abstract=True, domain=billing):
        order_id: str | None = None

    with pytest.raises(IncorrectUsageError) as error:

        class OrderPlaced(Placed, part_of=Order):
            pass

    message = str(error.value)
    assert "`Billing` from its base class `Placed`" in message
    assert "`Shop` from its `part_of` class `Order`" in message


def test_a_decorated_part_of_class_passes_no_domain():
    shop = Domain(name="Shop")

    @shop.aggregate
    class Order:
        name: str | None = None

    class OrderPlaced(Event, part_of=Order):
        order_id: str | None = None

    assert shop.registry.events == {}


def test_a_registered_base_passes_no_domain():
    shop = Domain(name="Shop")
    try:
        shop.register(RegisteredOrder)

        class Special(RegisteredOrder):
            code: str | None = None

        registered = [record.cls for record in shop.registry.aggregates.values()]
        assert registered == [RegisteredOrder]
    finally:
        shop.close()


def test_a_decorated_event_on_a_class_form_aggregate_registers_once():
    shop = Domain(name="Shop")

    class Order(Aggregate, domain=shop):
        name: str | None = None

    @shop.event(part_of=Order)
    class OrderPlaced:
        order_id: str | None = None

    shop.init(traverse=False)

    events = [record.cls for record in shop.registry.events.values()]
    assert events == [OrderPlaced]


def test_a_decorated_database_model_with_a_part_of_keyword_registers_once():
    shop = Domain(name="Shop")

    class Order(Aggregate, domain=shop):
        name: str | None = None

    @shop.database_model(schema_name="orders")
    class OrderModel(DatabaseModel, part_of=Order):
        pass

    models = [record.cls for record in shop.registry.database_models.values()]
    assert models == [OrderModel]
    assert OrderModel.meta_.schema_name == "orders"


def test_a_second_database_model_for_the_same_target_raises():
    shop = Domain(name="Shop")

    class Order(Aggregate, domain=shop):
        name: str | None = None

    class OrderModel(DatabaseModel, part_of=Order):
        pass

    with pytest.raises(IncorrectUsageError, match="already registered"):

        class OtherOrderModel(DatabaseModel, part_of=Order):
            pass


def test_a_decorated_subclass_of_an_abstract_base_registers_once():
    shop = Domain(name="Shop")

    class Base(Aggregate, abstract=True, domain=shop):
        label: str | None = None

    @shop.aggregate
    class Order(Base):
        name: str | None = None

    shop.init(traverse=False)

    registered = [record.cls for record in shop.registry.aggregates.values()]
    assert registered == [Order]


def test_a_class_takes_the_domain_of_each_class_in_its_part_of_list():
    shop = Domain(name="Shop")

    class Order(Aggregate, domain=shop):
        name: str | None = None

    class Account(Aggregate, domain=shop):
        name: str | None = None

    class Transfer(DomainService, part_of=[Order, Account]):
        pass

    records = [record.cls for record in shop.registry.domain_services.values()]
    assert records == [Transfer]


def test_a_part_of_list_naming_different_domains_raises():
    shop = Domain(name="Shop")
    billing = Domain(name="Billing")

    class Order(Aggregate, domain=shop):
        name: str | None = None

    class Account(Aggregate, domain=billing):
        name: str | None = None

    with pytest.raises(IncorrectUsageError, match="`Shop`.*`Billing`"):

        class Transfer(DomainService, part_of=[Order, Account]):
            pass


def test_a_projector_takes_the_domain_of_its_projection():
    shop = Domain(name="Shop")

    class Order(Aggregate, domain=shop):
        name: str | None = None

    class OrderSummary(Projection, domain=shop):
        order_id: str = auto(identifier=True)

    class OrderSummaryProjector(
        Projector, projector_for=OrderSummary, aggregates=[Order]
    ):
        pass

    records = [record.cls for record in shop.registry.projectors.values()]
    assert records == [OrderSummaryProjector]


def test_an_upcaster_takes_the_domain_of_its_event():
    shop = Domain(name="Shop")

    class Order(Aggregate, domain=shop):
        name: str | None = None

    class OrderPlaced(Event, part_of=Order, version=2):
        order_id: str | None = None

    class OrderPlacedV1ToV2(
        Upcaster, event_type=OrderPlaced, from_version=1, to_version=2
    ):
        def upcast(self, data):
            return data

    records = [record.cls for record in shop.registry.upcasters.values()]
    assert records == [OrderPlacedV1ToV2]


def test_a_part_of_name_gives_no_domain():
    shop = Domain(name="Shop")

    class Order(Aggregate, domain=shop):
        items: list["LineItem"] = field(default_factory=list)

    class LineItem(Entity, part_of="Order"):
        sku: str | None = None

    assert list(shop.registry.entities) == []


def test_a_subclass_reads_no_part_of_from_its_parents_meta():
    shop = Domain(name="Shop")

    class Order(Aggregate, domain=shop):
        items: list["LineItem"] = field(default_factory=list)

    @shop.entity(part_of=Order)
    class LineItem(Entity):
        sku: str | None = None

    class SpecialItem(LineItem):
        code: str | None = None

    entities = [record.cls for record in shop.registry.entities.values()]
    assert entities == [LineItem]
    assert SpecialItem not in entities


def test_a_subclass_with_no_keywords_names_the_part_of_it_needs():
    shop = Domain(name="Shop")

    class Order(Aggregate, domain=shop):
        name: str | None = None

    class OrderEvent(Event, part_of=Order, abstract=True):
        order_id: str | None = None

    with pytest.raises(
        IncorrectUsageError,
        match="takes no class keywords from its base class `OrderEvent`. "
        "Restate `part_of`",
    ):

        class Placed(OrderEvent):
            pass


def test_a_base_holding_no_domain_object_raises():
    class Order(Aggregate):
        name: str | None = None

    setattr(Order, CLASS_DOMAIN, "Shop")

    with pytest.raises(ConfigurationError, match="holds 'Shop' in place of"):

        class Special(Order):
            code: str | None = None
