import datetime
import threading
from enum import Enum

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
    invariant,
)
from protean.exceptions import ValidationError
from protean.fields import HasMany, Identifier, field
from protean.fields import ValueObject as ValueObjectField
from protean.fields.spec import is_rebuilding, rebuilding
from protean.utils.mixins import handle


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"


def now_utc() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def make_ref() -> str:
    return "REF-1"


class LineItem(Entity):
    sku: str = field(default="SKU")
    checked: bool = field(default=False, init=False)


class Order(Aggregate):
    customer: str | None = None
    status: OrderStatus = field(default=OrderStatus.DRAFT, init=False)
    items = HasMany(LineItem)

    def place(self) -> None:
        self.status = OrderStatus.PLACED

    @invariant.post
    def a_placed_order_has_items(self):
        if self.status == OrderStatus.PLACED and not self.items:
            raise ValidationError({"status": ["A placed order needs items"]})


class Basket(Aggregate):
    status: OrderStatus = field(default=OrderStatus.DRAFT, init=False)


class SpecialBasket(Basket):
    priority: int = 0


class OrderSummary(Projection):
    order_id: str = field(identifier=True)
    status: str = field(default="DRAFT", init=False)


class Money(ValueObject):
    amount: int = 0
    ref: str = field(default_factory=make_ref, init=False)


class Geo(ValueObject):
    lat: float = 0.0
    ref: str = field(default_factory=make_ref, init=False)


class Site(ValueObject):
    city: str = field(default="", min_length=0)
    geo = ValueObjectField(Geo)


class Label(ValueObject):
    name: str = field(default="", min_length=0)
    ref: str = field(default_factory=make_ref, init=False)

    def __init__(self, **kwargs):
        if isinstance(kwargs.get("name"), str):
            kwargs["name"] = kwargs["name"].strip().upper()
        super().__init__(**kwargs)


class Tags(ValueObject):
    items: list[int] = field(default_factory=list)


class PlaceOrder(Command):
    customer: str | None = None
    ref: str = field(default_factory=make_ref, init=False)


class OrderPlaced(Event):
    order_id: str | None = None
    placed_at: datetime.datetime = field(default_factory=now_utc, init=False)
    ref: str = field(default_factory=make_ref, init=False)


class OrderById(Query):
    order_id: str | None = None
    ref: str = field(default_factory=make_ref, init=False)


class Fulfilment(ProcessManager):
    order_id: Identifier()
    ref: str = field(default_factory=make_ref, init=False)

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_order_placed(self, event: OrderPlaced) -> None:
        pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(Basket)
    test_domain.register(SpecialBasket)
    test_domain.register(LineItem, part_of=Order)
    test_domain.register(OrderSummary)
    test_domain.register(Money)
    test_domain.register(Geo)
    test_domain.register(Site)
    test_domain.register(Label)
    test_domain.register(PlaceOrder, part_of=Order)
    test_domain.register(OrderPlaced, part_of=Order)
    test_domain.register(OrderById, part_of=OrderSummary)
    test_domain.register(Fulfilment, stream_categories=["test::order"])
    test_domain.init(traverse=False)


class TestAggregateConstructor:
    def test_passing_an_init_false_field_raises_type_error(self):
        with pytest.raises(TypeError) as exc:
            Order(status=OrderStatus.PLACED)

        assert "Order() got field `status`, which has `init=False`" in str(exc.value)

    def test_two_init_false_fields_are_named_together(self):
        with pytest.raises(TypeError) as exc:
            OrderPlaced(placed_at=now_utc(), ref="x")

        assert "fields `placed_at`, `ref`, which have `init=False`" in str(exc.value)

    def test_leaving_the_field_out_gives_the_default(self):
        assert Order().status == OrderStatus.DRAFT

    def test_a_field_without_init_false_is_accepted(self):
        assert Order(customer="Jane").customer == "Jane"

    def test_a_subclass_refuses_an_inherited_init_false_field(self):
        with pytest.raises(TypeError) as exc:
            SpecialBasket(status=OrderStatus.PLACED)

        assert "SpecialBasket() got field `status`, which has `init=False`" in str(
            exc.value
        )


class TestEntityAndProjectionConstructors:
    def test_an_entity_refuses_an_init_false_field(self):
        with pytest.raises(TypeError) as exc:
            LineItem(checked=True)

        assert "LineItem() got field `checked`, which has `init=False`" in str(
            exc.value
        )

    def test_a_projection_refuses_an_init_false_field(self):
        with pytest.raises(TypeError) as exc:
            OrderSummary(order_id="1", status="PLACED")

        assert "OrderSummary() got field `status`, which has `init=False`" in str(
            exc.value
        )


class TestAssignment:
    def test_a_method_sets_the_field(self):
        order = Order(items=[LineItem()])
        order.place()

        assert order.status == OrderStatus.PLACED
        assert order.to_dict()["status"] == "PLACED"

    def test_the_assignment_runs_the_invariants(self):
        order = Order()

        with pytest.raises(ValidationError) as exc:
            order.place()

        assert exc.value.messages["status"] == ["A placed order needs items"]

    def test_the_assignment_marks_a_loaded_aggregate_changed(self, test_domain):
        test_domain.repository_for(Order).add(Order(items=[LineItem()]))
        order = test_domain.repository_for(Order).query.all().first
        assert not order.state_.is_changed

        order.place()

        assert order.state_.is_changed

    def test_the_assignment_validates_the_value(self):
        order = Order()

        with pytest.raises(ValidationError) as exc:
            order.status = "NOT-A-STATUS"

        assert "status" in exc.value.messages
        assert order.status == OrderStatus.DRAFT


class TestOtherElements:
    @pytest.mark.parametrize(
        "element",
        [Money, PlaceOrder, OrderPlaced, OrderById],
        ids=lambda e: e.__name__,
    )
    def test_passing_ref_raises_type_error(self, element):
        with pytest.raises(TypeError) as exc:
            element(ref="x")

        assert f"{element.__name__}() got field `ref`, which has `init=False`" in str(
            exc.value
        )

    def test_a_process_manager_refuses_ref(self):
        with pytest.raises(TypeError) as exc:
            Fulfilment(order_id="1", ref="x")

        assert "Fulfilment() got field `ref`, which has `init=False`" in str(exc.value)

    def test_an_event_refuses_placed_at(self):
        with pytest.raises(TypeError) as exc:
            OrderPlaced(placed_at=now_utc())

        assert "OrderPlaced() got field `placed_at`, which has `init=False`" in str(
            exc.value
        )

    @pytest.mark.parametrize(
        "element",
        [Money, PlaceOrder, OrderPlaced, OrderById],
        ids=lambda e: e.__name__,
    )
    def test_leaving_ref_out_gives_the_factory_value(self, element):
        assert element().ref == "REF-1"


class TestReplace:
    def test_replacing_another_field_keeps_the_init_false_value(self):
        money = Money._rebuild_from_values(amount=1, ref="KEPT")

        replaced = money.replace(amount=2)

        assert replaced.amount == 2
        assert replaced.ref == "KEPT"

    def test_replacing_the_init_false_field_raises_type_error(self):
        with pytest.raises(TypeError) as exc:
            Money(amount=1).replace(ref="x")

        assert "Money() got field `ref`, which has `init=False`" in str(exc.value)

    def test_replace_refuses_the_field_inside_a_rebuild(self):
        money = Money(amount=1)

        with rebuilding(), pytest.raises(TypeError):
            money.replace(ref="x")

    def test_replace_refuses_the_field_of_an_embedded_value_object(self):
        site = Site(city="Pune", geo=Geo(lat=1.0))

        with pytest.raises(TypeError) as exc:
            site.replace(geo={"lat": 2.0, "ref": "FORGED"})

        assert "Geo() got field `ref`, which has `init=False`" in str(exc.value)

    def test_replace_refuses_the_embedded_field_inside_a_rebuild(self):
        site = Site(city="Pune", geo=Geo(lat=1.0))

        with rebuilding(), pytest.raises(TypeError):
            site.replace(geo={"lat": 2.0, "ref": "FORGED"})

    def test_replace_runs_the_class_initializer(self):
        label = Label._rebuild_from_values(name="A", ref="KEPT")

        replaced = label.replace(name="  b ")

        assert replaced.name == "B"
        assert replaced.ref == "KEPT"

    def test_replace_through_a_class_initializer_refuses_the_field(self):
        with pytest.raises(TypeError):
            Label(name="a").replace(ref="x")

    def test_the_exemption_ends_with_the_replace_call(self):
        Label(name="a").replace(name="b")

        with pytest.raises(TypeError):
            Label(name="c", ref="x")

    def test_replace_takes_the_items_of_an_iterator(self):
        tags = Tags(items=[0])

        assert tags.replace(items=iter([1, 2])).items == [1, 2]

    def test_replace_builds_an_embedded_value_object_from_a_dict(self):
        site = Site(city="Pune", geo=Geo(lat=1.0))

        replaced = site.replace(geo={"lat": 2.0})

        assert replaced.geo.lat == 2.0
        assert replaced.geo.ref == "REF-1"

    def test_replace_reports_a_bad_embedded_value_by_field(self):
        site = Site(city="Pune", geo=Geo(lat=1.0))

        with pytest.raises(ValidationError) as exc:
            site.replace(geo={"lat": "north"})

        assert "geo.lat" in exc.value.messages


class TestRebuildFlag:
    def test_the_rebuild_method_accepts_the_field(self):
        order = Basket._rebuild_from_values(status=OrderStatus.PLACED)

        assert order.status == OrderStatus.PLACED

    def test_the_query_rebuild_method_accepts_the_field(self):
        query = OrderById._rebuild_from_values(order_id="o-1", ref="STORED")

        assert query.ref == "STORED"

    def test_the_process_manager_rebuild_method_accepts_the_field(self):
        manager = Fulfilment._rebuild_from_values(order_id="o-1", ref="STORED")

        assert manager.ref == "STORED"

    def test_an_event_built_with_rebuild_accepts_the_field(self):
        event = OrderPlaced(ref="STORED", _rebuild=True)

        assert event.ref == "STORED"

    def test_the_flag_is_off_after_a_rebuild_returns(self):
        Basket._rebuild_from_values(status=OrderStatus.PLACED)

        assert is_rebuilding() is False
        with pytest.raises(TypeError):
            Basket(status=OrderStatus.PLACED)

    def test_the_flag_is_off_after_a_rebuild_raises(self):
        with pytest.raises(ValidationError):
            Basket._rebuild_from_values(status="NOT-A-STATUS")

        assert is_rebuilding() is False
        with pytest.raises(TypeError):
            Basket(status=OrderStatus.PLACED)

    def test_a_nested_rebuild_keeps_the_outer_flag(self):
        with rebuilding():
            Basket._rebuild_from_values(status=OrderStatus.PLACED)

            assert is_rebuilding() is True
            assert Basket(status=OrderStatus.PLACED).status == OrderStatus.PLACED

        assert is_rebuilding() is False

    def test_a_rebuild_on_one_thread_leaves_another_thread_refusing(self):
        inside = threading.Event()
        release = threading.Event()
        outcome: list[str] = []

        def hold_a_rebuild() -> None:
            with rebuilding():
                inside.set()
                release.wait(timeout=5)

        def construct() -> None:
            try:
                Basket(status=OrderStatus.PLACED)
                outcome.append("accepted")
            except TypeError:
                outcome.append("refused")

        holder = threading.Thread(target=hold_a_rebuild)
        holder.start()
        try:
            assert inside.wait(timeout=5)
            other = threading.Thread(target=construct)
            other.start()
            other.join(timeout=5)
        finally:
            release.set()
            holder.join(timeout=5)

        assert outcome == ["refused"]
