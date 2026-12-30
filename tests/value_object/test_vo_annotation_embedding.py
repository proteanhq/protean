"""A value object named in a type annotation embeds as one nested field.

The annotation can name the class, or name it in a string that
``Domain.init()`` resolves. ``field()`` gives such a field its options.
"""

from typing import Annotated, Literal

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
from protean.domain.resolver import _names_in
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    ValidationError,
)
from protean.fields import HasOne, String, auto, field
from protean.fields import ValueObject as ValueObjectField
from protean.ir.builder import IRBuilder
from protean.utils import fqn
from protean.utils.mixins import handle
from protean.utils.reflection import fields
from tests.shared import provider_adapter

from . import vo_annotation_elements, vo_cross_module_geo


class Address(ValueObject):
    city: str | None = field(max_length=50, default=None)


class Email(ValueObject):
    address: str = field(max_length=254)


class Tag(ValueObject):
    label: str | None = field(max_length=20, default=None)


# Only DeferredParcel is registered in the test that uses this chain. Building
# each deferred field exposes the next module-level value object.
class DeferredParcel(ValueObject):
    destination: "DeferredDestination | None" = field(
        default=None, description="Where to ship"
    )


class DeferredDestination(ValueObject):
    geo: "DeferredGeo | None" = field(default=None)


class DeferredGeo(ValueObject):
    lat: str


MAX_STOPS = 5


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
        item: "OrderItem | None" = None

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
        __annotations__ = {"order_id": str, "shipping_address": written}
        order_id = auto(identifier=True)
        shipping_address = None

    class Destination(ValueObject):
        city: str

    domain.register(OrderView)
    domain.register(Destination)
    return OrderView


def _query(domain, written):
    class OrderView(Projection):
        order_id: str = auto(identifier=True)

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
        order_id: str | None = None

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
            item: "OrderItem | None" = None

        class OrderItem(Entity, part_of=Order):
            shipping_address: Address | None = None

        test_domain.register(Order)
        test_domain.register(OrderItem)
        test_domain.init(traverse=False)

        item = OrderItem(shipping_address=Address(city="Pune"))

        assert item.shipping_address == Address(city="Pune")
        assert item.to_dict()["shipping_address"] == {"city": "Pune"}
        assert "shipping_address_city" not in fields(OrderItem)
        assert not hasattr(item, "shipping_address_city")

    def test_from_dict_builds_the_value_object(self, test_domain):
        class Order(Aggregate):
            shipping_address: Address | None = None

        test_domain.register(Order)
        test_domain.init(traverse=False)

        order = Order.from_dict({"shipping_address": {"city": "Pune"}})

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

    def test_an_aggregate_annotation_still_raises(self):
        class Shipment(Aggregate):
            code: str | None = None

        with pytest.raises(IncorrectUsageError, match="`shipment`"):

            class Order(Aggregate):
                shipment: Shipment = field()

    def test_an_entity_annotation_builds_a_child_field(self):
        class Shipment(Entity):
            code: str | None = None

        class Order(Aggregate):
            shipment: Shipment = field()

        assert isinstance(fields(Order)["shipment"], HasOne)


class TestCollections:
    def test_aggregate_list_and_dict(self, test_domain):
        class Order(Aggregate):
            addresses: list[Address] = field(default_factory=list)
            tags: dict[str, Tag] = field(default_factory=dict)

        test_domain.register(Order)
        test_domain.init(traverse=False)

        order = Order.from_dict(
            {"addresses": [{"city": "Pune"}], "tags": {"a": Tag(label="x")}}
        )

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

        event = OrderPlaced.from_dict(
            {"addresses": [Address(city="Pune")], "tags": {"a": {"label": "x"}}}
        )

        assert OrderPlaced().tags == {}
        assert event.addresses == [Address(city="Pune")]
        assert event.tags == {"a": Tag(label="x")}

    def test_list_of_a_value_object_named_later(self, test_domain):
        class Order(Aggregate):
            stops: list["Destination"] = field(default_factory=list)

        class Destination(ValueObject):
            city: str

        test_domain.register(Order)
        test_domain.register(Destination)
        test_domain.init(traverse=False)

        order = Order.from_dict({"stops": [{"city": "Pune"}]})

        assert order.stops == [Destination(city="Pune")]
        assert order.to_dict()["stops"] == [{"city": "Pune"}]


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
        destination = test_domain.registry.value_objects[
            next(iter(test_domain.registry.value_objects))
        ].cls
        assert fields(element)["shipping_address"]._python_type == destination | None
        value = element.model_validate(
            {"shipping_address": destination(city="Pune")}
        ).shipping_address
        assert value == destination(city="Pune")

    @pytest.mark.parametrize("kind", list(ELEMENT_KINDS))
    def test_undefined_name_raises_at_init(self, test_domain, kind):
        element = ELEMENT_KINDS[kind](test_domain, "Addres | None")

        with pytest.raises(ConfigurationError) as exc_info:
            test_domain.init(traverse=False)

        assert f"`{element.__name__}.shipping_address` {_unresolved('Addres')}" in str(
            exc_info.value
        )

    def test_undefined_quoted_generic_argument_raises_at_init(self, test_domain):
        class Order(Aggregate):
            addresses: "list['Addres']" = None  # noqa: F821 - undefined on purpose

        test_domain.register(Order)

        with pytest.raises(ConfigurationError) as exc_info:
            test_domain.init(traverse=False)

        assert f"`Order.addresses` {_unresolved('Addres')}" in str(exc_info.value)

    def test_ambiguous_quoted_generic_argument_raises_at_init(self, test_domain):
        class Order(Aggregate):
            addresses: "list['Place']" = None  # noqa: F821 - ambiguous on purpose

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

        with pytest.raises(ConfigurationError) as exc_info:
            test_domain.init(traverse=False)

        assert "matches more than one registered element" in str(exc_info.value)
        assert "Place" in str(exc_info.value)

    def test_type_name_scan_skips_literal_values_and_annotation_metadata(self):
        assert _names_in("list['Addres']") == ["Addres", "list"]
        assert _names_in("Literal['Addres']") == ["Literal"]
        assert _names_in("Annotated['Destination', metadata]") == [
            "Annotated",
            "Destination",
        ]
        assert _names_in(Literal["Addres"]) == []
        assert _names_in(Annotated[str, "metadata"]) == []
        assert _names_in("String('Addres')") == ["String"]

    def test_value_object_reports_an_undefined_quoted_generic_argument(
        self, test_domain
    ):
        class Address(ValueObject):
            addresses: "list['Addres']" = None  # noqa: F821 - undefined on purpose

        test_domain.register(Address)

        with pytest.raises(ConfigurationError) as exc_info:
            test_domain.init(traverse=False)

        assert f"`Address.addresses` {_unresolved('Addres')}" in str(exc_info.value)

    def test_aggregate_value_after_init(self, test_domain):
        order_cls = _aggregate(test_domain, "Destination | None")
        test_domain.init(traverse=False)

        order = order_cls.from_dict({"shipping_address": {"city": "Pune"}})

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
        assert Order.from_dict(
            {"shipping_address": {"city": "Pune"}}
        ).shipping_address == Destination(city="Pune")

    def test_value_object_field_call_with_a_later_name_builds_its_spec(
        self, test_domain
    ):
        class Parcel(ValueObject):
            destination: "Destination | None" = field(
                default=None, description="Where to ship"
            )

        class Destination(ValueObject):
            city: str

        test_domain.register(Parcel)
        test_domain.register(Destination)
        test_domain.init(traverse=False)

        assert fields(Parcel)["destination"].description == "Where to ship"
        assert Parcel.from_dict(
            {"destination": {"city": "Pune"}}
        ).destination == Destination(city="Pune")

    def test_deferred_fields_discover_unregistered_value_objects(self, test_domain):
        test_domain.register(DeferredParcel)
        test_domain.init(traverse=False)

        parcel = DeferredParcel.from_dict({"destination": {"geo": {"lat": "18.5"}}})

        assert fields(DeferredParcel)["destination"].description == "Where to ship"
        assert parcel.destination == DeferredDestination(geo=DeferredGeo(lat="18.5"))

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
        test_domain.register(Shipment)

        test_domain.init(traverse=False)

        assert "Shipment" not in test_domain._pending_class_resolutions

    def test_field_call_with_a_later_entity_name_builds_a_child_field(
        self, test_domain
    ):
        class Order(Aggregate):
            shipment: "Shipment | None" = field(default=None)

        class Shipment(Entity, part_of=Order):
            code: str | None = None

        test_domain.register(Order)
        test_domain.register(Shipment)
        test_domain.init(traverse=False)

        assert isinstance(fields(Order)["shipment"], HasOne)
        assert Order(shipment=Shipment(code="S-1")).shipment.code == "S-1"

    def test_field_call_with_an_earlier_entity_name_builds_a_child_field(
        self, test_domain
    ):
        class Shipment(Entity, part_of="Order"):
            code: str | None = None

        class Order(Aggregate):
            shipment: "Shipment | None" = field(default=None)

        test_domain.register(Order)
        test_domain.register(Shipment)
        test_domain.init(traverse=False)

        assert isinstance(fields(Order)["shipment"], HasOne)
        assert Order(shipment=Shipment(code="S-1")).shipment.code == "S-1"

    def test_name_in_another_module_resolves(self, test_domain):
        test_domain.register(vo_annotation_elements.Site)
        test_domain.register(vo_cross_module_geo.Geo)
        test_domain.init(traverse=False)

        site = vo_annotation_elements.Site.from_dict({"geo": {"lat": "18.5"}})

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

        with pytest.raises(ConfigurationError) as exc_info:
            test_domain.init(traverse=False)

        assert "matches more than one registered element" in str(exc_info.value)
        assert "Place" in str(exc_info.value)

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

        order = order_cls.from_dict({"shipping_address": {"city": "Pune"}})

        assert fields(order_cls)["shipping_address"].description == "Ship here"
        assert order.shipping_address == vo_annotation_elements.Address(city="Pune")

    def test_later_unregistered_value_objects_finish_initialization(self, test_domain):
        consignment_cls = vo_annotation_elements.Consignment
        address_cls = vo_annotation_elements.ConsignmentAddress
        geo_cls = vo_annotation_elements.ConsignmentGeo
        test_domain.register(consignment_cls)
        test_domain.init(traverse=False)

        consignment = consignment_cls.from_dict({"address": {"geo": {"lat": "18.5"}}})
        assert consignment.address == address_cls(geo=geo_cls(lat="18.5"))
        assert fields(address_cls)["geo"].description == "Where to deliver"

        ir = IRBuilder(test_domain).build()
        value_objects = ir["clusters"][fqn(consignment_cls)]["value_objects"]
        assert fqn(address_cls) in value_objects
        assert fqn(geo_cls) in value_objects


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


class TestDeferredFieldCallChecks:
    def _declare(self, domain, **options):
        class Order(Aggregate):
            shipping_address: "Destination | None" = field(**options)

        class Destination(ValueObject):
            city: str

        domain.register(Order)
        domain.register(Destination)
        return Order, Destination

    def _declare_on_immutable_element(self, domain, kind):
        if kind == "query":

            class Owner(Projection):
                order_id: str = auto(identifier=True)
        else:

            class Owner(Aggregate):
                name: str | None = None

        base = {"command": Command, "event": Event, "query": Query}[kind]

        class Element(base, part_of=Owner):
            address: "Destination | None" = field(default=None, frozen=True)

        class Destination(ValueObject):
            city: str

        domain.register(Owner)
        domain.register(Element)
        domain.register(Destination)
        return Element

    @pytest.mark.parametrize("kind", ["command", "event", "query"])
    def test_frozen_on_an_immutable_element_raises_at_init(self, test_domain, kind):
        element = self._declare_on_immutable_element(test_domain, kind)

        with pytest.raises(IncorrectUsageError) as exc_info:
            test_domain.init(traverse=False)

        assert "Field `address`" in str(exc_info.value)
        assert "never changes after it is built" in str(exc_info.value)
        assert element.__name__ in str(exc_info.value)

    def test_a_default_the_field_rejects_raises_at_init(self, test_domain):
        self._declare(test_domain, default="nope")

        with pytest.raises(IncorrectUsageError) as exc_info:
            test_domain.init(traverse=False)

        assert "Field `shipping_address` has the default `'nope'`" in str(
            exc_info.value
        )

    def test_a_mutable_default_raises_at_init(self, test_domain):
        class Order(Aggregate):
            addresses: "list[Destination]" = field(default=[])

        class Destination(ValueObject):
            city: str

        test_domain.register(Order)
        test_domain.register(Destination)

        with pytest.raises(IncorrectUsageError, match="mutable default"):
            test_domain.init(traverse=False)

    def test_a_type_bound_option_raises_at_init(self, test_domain):
        self._declare(test_domain, default=None, max_length=5)

        with pytest.raises(IncorrectUsageError) as exc_info:
            test_domain.init(traverse=False)

        assert "`shipping_address`" in str(exc_info.value)
        assert "max_length" in str(exc_info.value)

    def test_an_error_messages_key_with_no_check_raises_at_init(self, test_domain):
        self._declare(test_domain, default=None, error_messages={"max_length": "x"})

        with pytest.raises(IncorrectUsageError, match="no `max_length` check"):
            test_domain.init(traverse=False)

    def test_frozen_init_false_with_no_default_raises_at_init(self, test_domain):
        class Order(Aggregate):
            shipping_address: "Destination" = field(frozen=True, init=False)

        class Destination(ValueObject):
            city: str

        test_domain.register(Order)
        test_domain.register(Destination)

        with pytest.raises(IncorrectUsageError, match="`shipping_address`"):
            test_domain.init(traverse=False)

    def test_a_default_factory_builds_each_default(self, test_domain):
        class Order(Aggregate):
            stops: "list[Destination]" = field(
                default_factory=list, description="Stops"
            )

        class Destination(ValueObject):
            city: str

        test_domain.register(Order)
        test_domain.register(Destination)
        test_domain.init(traverse=False)

        first, second = Order(), Order()
        first.stops.append(Destination(city="Pune"))

        assert fields(Order)["stops"].description == "Stops"
        assert second.stops == []

    def test_unique_reaches_the_field_meta(self, test_domain):
        class Customer(Aggregate):
            email: "Mailbox" = field(unique=True)

        class Mailbox(ValueObject):
            address: str = field(max_length=254)

        test_domain.register(Customer)
        test_domain.register(Mailbox)
        test_domain.init(traverse=False)
        repo = test_domain.repository_for(Customer)
        repo.add(Customer(email=Mailbox(address="a@example.com")))

        assert Customer.__protean_field_meta__["email"].unique is True
        with pytest.raises(ValidationError) as exc_info:
            repo.add(Customer(email=Mailbox(address="a@example.com")))
        assert "email" in _errors(exc_info)


class TestInheritedDeferredFieldCall:
    def _assert_options_kept(self, child, destination):
        spec = child.__protean_field_meta__["shipping_address"]
        assert spec.unique is True
        assert fields(child)["shipping_address"].description == "Where to ship"
        with pytest.raises(TypeError, match="note"):
            child(note="x")
        record = child(shipping_address=destination(city="Pune"))
        with pytest.raises(ValidationError):
            record.shipping_address = destination(city="Goa")

    def test_subclass_of_an_abstract_parent_keeps_the_options(self, test_domain):
        class Base(Aggregate, abstract=True):
            shipping_address: "Destination | None" = field(
                default=None, frozen=True, unique=True, description="Where to ship"
            )
            note: "Destination | None" = field(default=None, init=False)

        class Order(Base):
            pass

        class Destination(ValueObject):
            city: str = field(max_length=50)

        test_domain.register(Order)
        test_domain.register(Destination)
        test_domain.init(traverse=False)

        self._assert_options_kept(Order, Destination)

    def test_subclass_of_a_registered_parent_keeps_the_options(self, test_domain):
        class Order(Aggregate):
            shipping_address: "Destination | None" = field(
                default=None, frozen=True, unique=True, description="Where to ship"
            )
            note: "Destination | None" = field(default=None, init=False)

        class RushOrder(Order):
            pass

        class Destination(ValueObject):
            city: str = field(max_length=50)

        test_domain.register(Order)
        test_domain.register(RushOrder)
        test_domain.register(Destination)
        test_domain.init(traverse=False)

        self._assert_options_kept(Order, Destination)
        self._assert_options_kept(RushOrder, Destination)

    def test_an_assignment_style_override_replaces_the_deferred_parent(
        self, test_domain
    ):
        class Base(Aggregate, abstract=True):
            address: "Destination | None" = field(default=None, description="parent")

        class Order(Base):
            address = String(default="final", description="child")

        class Destination(ValueObject):
            city: str

        child_spec = Order.__protean_field_meta__["address"]
        test_domain.register(Order)
        test_domain.register(Destination)
        test_domain.init(traverse=False)

        assert Order.__protean_field_meta__["address"] is child_spec
        assert Order().address == "final"
        assert fields(Order)["address"].description == "child"

    def test_a_type_bound_option_on_the_parent_raises_at_init(self, test_domain):
        class Base(Aggregate, abstract=True):
            shipping_address: "Destination | None" = field(default=None, max_length=5)

        class Order(Base):
            pass

        class Destination(ValueObject):
            city: str

        test_domain.register(Order)
        test_domain.register(Destination)

        with pytest.raises(IncorrectUsageError, match="max_length"):
            test_domain.init(traverse=False)


class TestMoreFieldOptions:
    def test_error_messages_replace_the_required_text(self, test_domain):
        class Order(Aggregate):
            shipping_address: Address = field(
                error_messages={"required": "Give an address"}
            )

        test_domain.register(Order)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc_info:
            Order()
        assert _errors(exc_info)["shipping_address"] == ["Give an address"]

    def test_validators_run_on_the_value(self, test_domain):
        def no_goa(value):
            if value.city == "Goa":
                raise ValidationError({"shipping_address": ["No shipping to Goa"]})

        class Order(Aggregate):
            shipping_address: Address = field(validators=[no_goa])

        test_domain.register(Order)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc_info:
            Order(shipping_address=Address(city="Goa"))
        assert "No shipping to Goa" in str(_errors(exc_info))

    def test_deprecated_and_renamed_from_read_back(self, test_domain):
        class Order(Aggregate):
            shipping_address: Address | None = field(
                default=None, deprecated="0.19", renamed_from="address"
            )

        test_domain.register(Order)
        test_domain.init(traverse=False)

        spec = Order.__protean_field_meta__["shipping_address"]
        assert spec.deprecated == {"since": "0.19"}
        assert spec.renamed_from == ["address"]

    def test_a_set_of_value_objects(self, test_domain):
        class Order(Aggregate):
            tags: set[Tag] = field(default_factory=set)

        test_domain.register(Order)
        test_domain.init(traverse=False)

        assert Order.from_dict({"tags": [{"label": "x"}, {"label": "x"}]}).tags == {
            Tag(label="x")
        }

    def test_a_bare_annotation_is_required(self, test_domain):
        class Order(Aggregate):
            shipping_address: Address

        test_domain.register(Order)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc_info:
            Order()
        assert _errors(exc_info)["shipping_address"] == ["is required"]


class TestLookup:
    def test_a_registered_value_object_wins_over_the_module(self, test_domain):
        class Spot(ValueObject):
            code: str

        test_domain.register(vo_annotation_elements.Parcel)
        test_domain.register(Spot)
        test_domain.init(traverse=False)

        parcel = vo_annotation_elements.Parcel.from_dict({"spot": {"code": "x"}})

        assert parcel.spot == Spot(code="x")

    def test_a_function_name_defined_before_the_class_resolves(self, test_domain):
        Region = str

        class Order(Aggregate):
            stops: "dict[Region, Stop] | None" = None

        class Stop(ValueObject):
            city: str

        test_domain.register(Order)
        test_domain.register(Stop)
        test_domain.init(traverse=False)

        order = Order.from_dict({"stops": {"west": {"city": "Pune"}}})
        assert order.stops == {"west": Stop(city="Pune")}

    def test_a_name_that_is_not_a_type_raises_at_init(self, test_domain):
        class Order(Aggregate):
            stop: "Stop | MAX_STOPS" = None

        class Stop(ValueObject):
            city: str

        test_domain.register(Order)
        test_domain.register(Stop)

        with pytest.raises(IncorrectUsageError) as exc_info:
            test_domain.init(traverse=False)

        assert exc_info.value.args[0] == (
            "Field `stop` of `Order` is annotated `Stop | MAX_STOPS`, "
            "which does not evaluate to a type."
        )

    def test_a_registered_event_name_is_refused_as_a_field_type(self, test_domain):
        class Order(Aggregate):
            placed: "Placed | None" = None

        class Placed(Event, part_of=Order):
            code: str | None = None

        test_domain.register(Order)
        test_domain.register(Placed)

        with pytest.raises(IncorrectUsageError, match="`placed`"):
            test_domain.init(traverse=False)

    def test_a_module_entity_name_builds_a_child_field(self, test_domain):
        test_domain.register(vo_annotation_elements.Depot)
        test_domain.register(vo_annotation_elements.Crate)
        test_domain.init(traverse=False)

        assert isinstance(fields(vo_annotation_elements.Depot)["crate"], HasOne)
        assert "crate" not in vo_annotation_elements.Depot.model_fields

    def test_a_module_value_object_wins_over_an_unrelated_entity_name(
        self, test_domain
    ):
        class Place(Entity, part_of=vo_annotation_elements.Lodging):
            code: str | None = None

        test_domain.register(vo_annotation_elements.Lodging)
        test_domain.register(Place)
        test_domain.init(traverse=False)

        lodging = vo_annotation_elements.Lodging.from_dict(
            {"address": {"city": "Pune"}}
        )
        assert lodging.address == vo_annotation_elements.Place(city="Pune")

    def test_illegal_bare_annotation_raises_at_init_naming_the_owner(self, test_domain):
        class Basket(Aggregate):
            tags: "dict[int, Label]" = None

        class Label(ValueObject):
            text: str

        test_domain.register(Basket)
        test_domain.register(Label)

        with pytest.raises(IncorrectUsageError) as exc_info:
            test_domain.init(traverse=False)

        assert "`tags`" in str(exc_info.value)
        assert "Basket" in str(exc_info.value)


class TestIRPlacement:
    def test_entity_field_gives_a_value_object_entry(self, test_domain):
        class Order(Aggregate):
            item: "OrderItem | None" = None

        class OrderItem(Entity, part_of=Order):
            shipping_address: Address | None = None

        test_domain.register(Order)
        test_domain.register(OrderItem)
        test_domain.init(traverse=False)

        ir = IRBuilder(test_domain).build()
        cluster = ir["clusters"][fqn(Order)]
        entry = cluster["entities"][fqn(OrderItem)]["fields"]["shipping_address"]

        assert entry["kind"] == "value_object"
        assert entry["target"] == fqn(Address)
        assert "type" not in entry

    def test_the_value_object_moves_into_the_cluster(self, test_domain):
        class Order(Aggregate):
            shipping_address: Address | None = None

        test_domain.register(Order)
        test_domain.register(Address)
        test_domain.init(traverse=False)

        ir = IRBuilder(test_domain).build()

        assert fqn(Address) in ir["clusters"][fqn(Order)]["value_objects"]
