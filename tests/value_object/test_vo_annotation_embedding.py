"""A value object named in a type annotation embeds as one nested field.

The annotation can name the class, or name it in a string that
``Domain.init()`` resolves. ``field()`` gives such a field its options.
"""

import pytest

from protean import (
    Aggregate,
    Command,
    Entity,
    Event,
    ProcessManager,
    Projection,
    Query,
    ValueObject,
)
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    ValidationError,
)
from protean.fields import HasOne, Identifier, String, field
from protean.fields import ValueObject as ValueObjectField
from protean.ir.builder import IRBuilder
from protean.utils import fqn
from protean.utils.mixins import handle
from protean.utils.reflection import fields
from tests.shared import provider_adapter

from . import vo_annotation_elements, vo_cross_module_geo


class Address(ValueObject):
    city: String(max_length=50)


class Email(ValueObject):
    address: String(max_length=254)


class Tag(ValueObject):
    label: String(max_length=20)


def _ir_fields(domain, aggregate_cls) -> dict:
    ir = IRBuilder(domain).build()
    return ir["clusters"][fqn(aggregate_cls)]["aggregate"]["fields"]


def _errors(exc_info) -> dict:
    return exc_info.value.messages


def _unresolved(written: str) -> str:
    return f"has a type annotation that names undefined `{written}`"


# Each builder declares an element of one kind whose ``shipping_address``
# annotation is ``written``, then ``Destination`` after it, and returns the
# element. ``Destination`` is a local, so only ``Domain.init()`` resolves it.
def _aggregate(domain, written):
    class Order(Aggregate):
        __annotations__ = {"shipping_address": written}
        shipping_address = None

    class Destination(ValueObject):
        city: str

    domain.register(Order)
    domain.register(Destination)
    return Order


def _entity(domain, written):
    class Order(Aggregate):
        item = HasOne("OrderItem")

    class OrderItem(Entity, part_of=Order):
        __annotations__ = {"shipping_address": written}
        shipping_address = None

    class Destination(ValueObject):
        city: str

    domain.register(Order)
    domain.register(OrderItem)
    domain.register(Destination)
    return OrderItem


def _event(domain, written):
    class Order(Aggregate):
        name: str | None = None

    class OrderPlaced(Event, part_of=Order):
        __annotations__ = {"shipping_address": written}
        shipping_address = None

    class Destination(ValueObject):
        city: str

    domain.register(Order)
    domain.register(OrderPlaced)
    domain.register(Destination)
    return OrderPlaced


def _command(domain, written):
    class Order(Aggregate):
        name: str | None = None

    class PlaceOrder(Command, part_of=Order):
        __annotations__ = {"shipping_address": written}
        shipping_address = None

    class Destination(ValueObject):
        city: str

    domain.register(Order)
    domain.register(PlaceOrder)
    domain.register(Destination)
    return PlaceOrder


def _projection(domain, written):
    class OrderView(Projection):
        __annotations__ = {"shipping_address": written}
        order_id = Identifier(identifier=True)
        shipping_address = None

    class Destination(ValueObject):
        city: str

    domain.register(OrderView)
    domain.register(Destination)
    return OrderView


def _query(domain, written):
    class OrderView(Projection):
        order_id = Identifier(identifier=True)

    class FindOrders(Query, part_of=OrderView):
        __annotations__ = {"shipping_address": written}
        shipping_address = None

    class Destination(ValueObject):
        city: str

    domain.register(OrderView)
    domain.register(FindOrders)
    domain.register(Destination)
    return FindOrders


def _process_manager(domain, written):
    class Order(Aggregate):
        name: str | None = None

    class OrderPlaced(Event, part_of=Order):
        order_id = Identifier()

    class OrderFlow(ProcessManager, stream_categories=["test::order"]):
        __annotations__ = {"order_id": str | None, "shipping_address": written}
        order_id = None
        shipping_address = None

        @handle(OrderPlaced, start=True, correlate="order_id")
        def on_placed(self, event: OrderPlaced) -> None:
            self.order_id = event.order_id

    class Destination(ValueObject):
        city: str

    domain.register(Order)
    domain.register(OrderPlaced)
    domain.register(OrderFlow)
    domain.register(Destination)
    return OrderFlow


ELEMENT_KINDS = {
    "aggregate": _aggregate,
    "entity": _entity,
    "event": _event,
    "command": _command,
    "projection": _projection,
    "query": _query,
    "process_manager": _process_manager,
}


class TestBareAnnotation:
    def test_aggregate_holds_one_nested_value(self, test_domain):
        class Order(Aggregate):
            shipping_address: Address | None = None

        test_domain.register(Order)
        test_domain.init(traverse=False)

        order = Order(shipping_address=Address(city="Pune"))

        assert order.shipping_address == Address(city="Pune")
        assert order.to_dict()["shipping_address"] == {"city": "Pune"}
        assert "shipping_address_city" not in fields(Order)
        assert not hasattr(order, "shipping_address_city")

    def test_entity_holds_one_nested_value(self, test_domain):
        class Order(Aggregate):
            item = HasOne("OrderItem")

        class OrderItem(Entity, part_of=Order):
            shipping_address: Address | None = None

        test_domain.register(Order)
        test_domain.register(OrderItem)
        test_domain.init(traverse=False)

        item = OrderItem(shipping_address=Address(city="Pune"))

        assert item.shipping_address == Address(city="Pune")
        assert item.to_dict()["shipping_address"] == {"city": "Pune"}
        assert "shipping_address_city" not in fields(OrderItem)

    def test_a_dict_builds_the_value_object(self, test_domain):
        class Order(Aggregate):
            shipping_address: Address | None = None

        test_domain.register(Order)
        test_domain.init(traverse=False)

        order = Order(shipping_address={"city": "Pune"})

        assert order.shipping_address == Address(city="Pune")

    def test_repository_round_trip(self, test_domain):
        class Order(Aggregate):
            shipping_address: Address | None = None

        test_domain.register(Order)
        test_domain.init(traverse=False)
        order = Order(shipping_address=Address(city="Pune"))

        test_domain.repository_for(Order).add(order)
        stored = test_domain.repository_for(Order).get(order.id)

        assert stored.shipping_address == Address(city="Pune")


class TestFieldCall:
    def test_description_reads_back_and_the_field_is_required(self, test_domain):
        class Order(Aggregate):
            shipping_address: Address = field(description="Where to ship")

        test_domain.register(Order)
        test_domain.init(traverse=False)

        assert fields(Order)["shipping_address"].description == "Where to ship"
        with pytest.raises(ValidationError) as exc_info:
            Order()
        assert _errors(exc_info)["shipping_address"] == ["is required"]

    def test_a_type_bound_option_raises(self):
        with pytest.raises(IncorrectUsageError) as exc_info:

            class Order(Aggregate):
                shipping_address: Address = field(max_length=20)

        message = str(exc_info.value)
        assert "`shipping_address`" in message
        assert "max_length" in message

    def test_frozen_refuses_assignment(self, test_domain):
        class Order(Aggregate):
            shipping_address: Address = field(frozen=True)

        test_domain.register(Order)
        test_domain.init(traverse=False)
        order = Order(shipping_address=Address(city="Pune"))

        with pytest.raises(ValidationError) as exc_info:
            order.shipping_address = Address(city="Goa")
        assert "shipping_address" in _errors(exc_info)

    def test_init_false_refuses_a_value(self, test_domain):
        class Order(Aggregate):
            shipping_address: Address | None = field(default=None, init=False)

        test_domain.register(Order)
        test_domain.init(traverse=False)

        with pytest.raises(TypeError, match="shipping_address"):
            Order(shipping_address=Address(city="Pune"))

    def test_command_takes_a_default_and_a_description(self, test_domain):
        class Order(Aggregate):
            name: str | None = None

        class PlaceOrder(Command, part_of=Order):
            shipping_address: Address | None = field(
                default=None, description="Where to ship"
            )

        test_domain.register(Order)
        test_domain.register(PlaceOrder)
        test_domain.init(traverse=False)

        assert fields(PlaceOrder)["shipping_address"].description == "Where to ship"
        assert PlaceOrder().shipping_address is None

    @pytest.mark.parametrize("base", [Entity, Aggregate], ids=["entity", "aggregate"])
    def test_an_entity_or_aggregate_annotation_still_raises(self, base):
        class Shipment(base):
            code: str | None = None

        with pytest.raises(IncorrectUsageError, match="`shipment`"):

            class Order(Aggregate):
                shipment: Shipment = field()


class TestCollections:
    def test_aggregate_list_and_dict(self, test_domain):
        class Order(Aggregate):
            addresses: list[Address] = field(default_factory=list)
            tags: dict[str, Tag] = field(default_factory=dict)

        test_domain.register(Order)
        test_domain.init(traverse=False)

        order = Order(addresses=[{"city": "Pune"}], tags={"a": Tag(label="x")})

        assert Order().addresses == []
        assert order.addresses == [Address(city="Pune")]
        assert order.tags == {"a": Tag(label="x")}

    def test_event_list_and_dict(self, test_domain):
        class Order(Aggregate):
            name: str | None = None

        class OrderPlaced(Event, part_of=Order):
            addresses: list[Address] = field(default_factory=list)
            tags: dict[str, Tag] = field(default_factory=dict)

        test_domain.register(Order)
        test_domain.register(OrderPlaced)
        test_domain.init(traverse=False)

        event = OrderPlaced(
            addresses=[Address(city="Pune")], tags={"a": {"label": "x"}}
        )

        assert OrderPlaced().tags == {}
        assert event.addresses == [Address(city="Pune")]
        assert event.tags == {"a": Tag(label="x")}


class TestUnique:
    def _second_save_raises(self, domain):
        class Customer(Aggregate):
            email: Email = field(unique=True)

        domain.register(Customer)
        domain.init(traverse=False)
        repo = domain.repository_for(Customer)
        provider = provider_adapter(domain, "default")
        if hasattr(provider, "_metadata"):
            repo._dao
            provider._metadata.drop_all(provider._engine)
            provider._metadata.create_all(provider._engine)

        repo.add(Customer(email=Email(address="a@example.com")))

        with pytest.raises(ValidationError) as exc_info:
            repo.add(Customer(email=Email(address="a@example.com")))
        assert "email" in _errors(exc_info)

    def test_second_save_raises(self, test_domain):
        self._second_save_raises(test_domain)

    @pytest.mark.sqlite
    def test_second_save_raises_on_sqlite(self, test_domain):
        self._second_save_raises(test_domain)


class TestQuotedNames:
    @pytest.mark.parametrize("kind", list(ELEMENT_KINDS))
    def test_resolves_at_init(self, test_domain, kind):
        element = ELEMENT_KINDS[kind](test_domain, "Destination | None")

        test_domain.init(traverse=False)

        assert element.__pydantic_complete__
        assert "shipping_address" in fields(element)
        annotation = fields(element)["shipping_address"]._python_type
        assert "Destination" in repr(annotation)

    @pytest.mark.parametrize("kind", list(ELEMENT_KINDS))
    def test_undefined_name_raises_at_init(self, test_domain, kind):
        element = ELEMENT_KINDS[kind](test_domain, "Addres | None")

        with pytest.raises(ConfigurationError) as exc_info:
            test_domain.init(traverse=False)

        assert f"`{element.__name__}.shipping_address` {_unresolved('Addres')}" in str(
            exc_info.value
        )

    def test_aggregate_value_after_init(self, test_domain):
        order_cls = _aggregate(test_domain, "Destination | None")
        test_domain.init(traverse=False)

        order = order_cls(shipping_address={"city": "Pune"})

        assert order.shipping_address.city == "Pune"

    def test_event_resolves(self, test_domain):
        class Order(Aggregate):
            name: str | None = None

        class OrderShipped(Event, part_of=Order):
            address: "Addr | None" = None

        class Addr(ValueObject):
            city: str

        test_domain.register(Order)
        test_domain.register(OrderShipped)
        test_domain.register(Addr)
        test_domain.init(traverse=False)

        assert OrderShipped(address=Addr(city="Pune")).address == Addr(city="Pune")

    def test_event_undefined_name_raises(self, test_domain):
        class Order(Aggregate):
            name: str | None = None

        class OrderShipped(Event, part_of=Order):
            address: "Adr | None" = None  # noqa: F821 - undefined on purpose

        test_domain.register(Order)
        test_domain.register(OrderShipped)

        with pytest.raises(ConfigurationError) as exc_info:
            test_domain.init(traverse=False)

        assert f"`OrderShipped.address` {_unresolved('Adr')}" in str(exc_info.value)

    def test_field_call_with_an_undefined_name_raises_at_init(self, test_domain):
        class Order(Aggregate):
            shipping_address: "Addres | None" = field(default=None)  # noqa: F821

        test_domain.register(Order)

        with pytest.raises(ConfigurationError) as exc_info:
            test_domain.init(traverse=False)

        assert f"`Order.shipping_address` {_unresolved('Addres')}" in str(
            exc_info.value
        )

    def test_field_call_with_a_later_name_builds_its_spec(self, test_domain):
        class Order(Aggregate):
            shipping_address: "Destination | None" = field(
                default=None, description="Where to ship"
            )

        class Destination(ValueObject):
            city: str

        test_domain.register(Order)
        test_domain.register(Destination)
        test_domain.init(traverse=False)

        assert fields(Order)["shipping_address"].description == "Where to ship"
        assert Order(shipping_address={"city": "Pune"}).shipping_address == Destination(
            city="Pune"
        )

    def test_illegal_resolved_type_raises_at_init(self, test_domain):
        for element in vo_annotation_elements.declare_an_int_keyed_tag_map():
            test_domain.register(element)

        with pytest.raises(IncorrectUsageError, match="`tags`"):
            test_domain.init(traverse=False)

    def test_entity_name_is_left_alone(self, test_domain):
        class Order(Aggregate):
            shipment: "Shipment | None" = None

        class Shipment(Entity, part_of=Order):
            code: str | None = None

        test_domain.register(Order)
        test_domain.register(Shipment, part_of=Order)

        test_domain.init(traverse=False)

        assert "Shipment" not in test_domain._pending_class_resolutions

    def test_field_call_with_a_later_entity_name_raises_at_init(self, test_domain):
        class Order(Aggregate):
            shipment: "Shipment | None" = field(default=None)

        class Shipment(Entity, part_of=Order):
            code: str | None = None

        test_domain.register(Order)
        test_domain.register(Shipment, part_of=Order)

        with pytest.raises(IncorrectUsageError) as exc_info:
            test_domain.init(traverse=False)

        assert "Field `shipment` of `Order` is annotated with `Shipment`" in str(
            exc_info.value
        )

    def test_field_call_with_an_earlier_entity_name_raises_at_init(self, test_domain):
        class Shipment(Entity):
            code: str | None = None

        class Order(Aggregate):
            shipment: "Shipment | None" = field(default=None)

        test_domain.register(Order)
        test_domain.register(Shipment, part_of=Order)

        with pytest.raises(IncorrectUsageError) as exc_info:
            test_domain.init(traverse=False)

        assert "Field `shipment` is annotated with" in str(exc_info.value)

    def test_name_in_another_module_resolves(self, test_domain):
        test_domain.register(vo_annotation_elements.Site)
        test_domain.register(vo_cross_module_geo.Geo)
        test_domain.init(traverse=False)

        site = vo_annotation_elements.Site(geo={"lat": "18.5"})

        assert site.geo == vo_cross_module_geo.Geo(lat="18.5")

    def test_name_shared_by_two_value_objects_raises(self, test_domain):
        class Order(Aggregate):
            shipping_address: "Place | None" = None  # noqa: F821 - two classes share the name

        def declare_a_place():
            class Place(ValueObject):
                city: str

            return Place

        def declare_another_place():
            class Place(ValueObject):
                city: str

            return Place

        first, second = declare_a_place(), declare_another_place()
        test_domain.register(Order)
        test_domain.register(first)
        test_domain.register(second)

        with pytest.raises(ConfigurationError, match="Place"):
            test_domain.init(traverse=False)

    def test_second_init_records_no_duplicate(self, test_domain):
        class Order(Aggregate):
            shipping_address: "Addres | None" = None  # noqa: F821

        test_domain.register(Order)
        for _ in range(2):
            with pytest.raises(ConfigurationError):
                test_domain.init(traverse=False)

        assert len(test_domain._pending_class_resolutions["Addres"]) == 1


class TestModuleLevelFutureAnnotations:
    def test_later_name_resolves_with_its_options(self, test_domain):
        order_cls = vo_annotation_elements.Order
        test_domain.register(order_cls)
        test_domain.register(vo_annotation_elements.Address)
        test_domain.init(traverse=False)

        order = order_cls(shipping_address={"city": "Pune"})

        assert fields(order_cls)["shipping_address"].description == "Ship here"
        assert order.shipping_address == vo_annotation_elements.Address(city="Pune")


class TestIR:
    def test_field_call_gives_a_value_object_entry(self, test_domain):
        class Order(Aggregate):
            shipping_address: Address | None = field(
                default=None, description="Where to ship"
            )

        test_domain.register(Order)
        test_domain.init(traverse=False)

        entry = _ir_fields(test_domain, Order)["shipping_address"]

        assert entry["kind"] == "value_object"
        assert entry["target"] == fqn(Address)
        assert entry["description"] == "Where to ship"
        assert "type" not in entry

    def test_matches_the_value_object_field(self, test_domain):
        class Order(Aggregate):
            shipping_address: Address

        class Invoice(Aggregate):
            shipping_address = ValueObjectField(Address, required=True)

        test_domain.register(Order)
        test_domain.register(Invoice)
        test_domain.init(traverse=False)

        annotated = _ir_fields(test_domain, Order)["shipping_address"]
        declared = _ir_fields(test_domain, Invoice)["shipping_address"]

        for key in ("kind", "target", "required"):
            assert annotated[key] == declared[key]
