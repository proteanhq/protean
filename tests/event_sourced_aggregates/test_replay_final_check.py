"""``from_events`` starts from repeatable defaults and checks the state after the last event."""

import datetime
import warnings
from decimal import Decimal
from enum import Enum
from uuid import uuid4

import pytest
from pydantic import field_validator, root_validator, validator

from protean import Aggregate, Entity, Event, ValueObject, invariant
from protean.core._replay import _same_value
from protean.core.aggregate import apply
from protean.exceptions import ValidationError
from protean.fields import (
    Dict,
    HasMany,
    HasOne,
    Identifier,
    List,
    Reference,
    String,
    ValueObjectList,
    auto,
    field,
    timestamp,
)
from protean.fields import ValueObject as ValueObjectField

AFTER_REPLAY = (
    "holds `None` after the last event, and the field does not accept `None`. "
    "The creation event must carry it, and its `@apply` method must set it"
)

calls: list[str] = []


@pytest.fixture(autouse=True)
def clear_calls():
    calls.clear()


def _register(test_domain, *elements):
    for element in elements:
        test_domain.register(element)
    test_domain.init(traverse=False)


class Address(ValueObject):
    city: str


class Tier(Enum):
    BASIC = "basic"
    GOLD = "gold"


class Opened(Event, part_of="Account"):
    account_id = Identifier(required=True)


class Tagged(Event, part_of="Account"):
    account_id = Identifier(required=True)
    tag = String(required=True)


class Account(Aggregate, event_sourced=True):
    retries: int = 3
    rate: Decimal = field(default="1.50", precision=5, scale=2)
    tier: Tier = Tier.BASIC
    address: Address = Address(city="Pune")
    tags: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    labels: set[str] = field(default_factory=set)
    settings: dict[str, int] = field(default_factory=dict)
    codes = List(default=["a"])
    limits = Dict(default={"daily": 5})

    @apply
    def opened(self, event: Opened) -> None:
        self.id = event.account_id

    @apply
    def tagged(self, event: Tagged) -> None:
        self.tags.append(event.tag)
        self.labels.add(event.tag)
        self.settings[event.tag] = 1
        self.codes.append(event.tag)


class TestStartingValues:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        _register(test_domain, Account, Address, Opened, Tagged)

    def test_a_constant_default_and_an_empty_collection_need_no_event(self):
        account = Account.from_events([Opened(account_id="a-1")])

        assert account.id == "a-1"
        assert account.retries == 3
        assert (account.tags, account.labels, account.settings) == ([], set(), {})
        assert [type(v) for v in (account.tags, account.labels, account.settings)] == [
            type(v) for v in (Account().tags, Account().labels, Account().settings)
        ]

    def test_a_value_object_default_is_the_starting_value(self):
        account = Account.from_events([Opened(account_id="a-1")])

        assert account.address.city == "Pune"
        assert account.to_dict()["address"] == {"city": "Pune"}

    def test_starting_values_equal_the_values_of_the_constructor(self):
        built = Account(id="a-1")
        rebuilt = Account.from_events([Opened(account_id="a-1")])

        assert rebuilt.rate == Decimal("1.50")
        assert type(rebuilt.rate) is type(built.rate) is Decimal
        assert rebuilt.tier == built.tier
        assert type(rebuilt.tier) is type(built.tier)
        assert {**rebuilt.to_dict(), "_version": -1} == built.to_dict()

    def test_no_two_collections_are_the_same_object(self):
        first = Account.from_events([Opened(account_id="a-1")])
        second = Account.from_events([Opened(account_id="a-2")])

        collections = [first.tags, first.notes, second.tags, second.notes]
        assert len({id(collection) for collection in collections}) == 4

    def test_a_constant_collection_default_is_copied_for_each_aggregate(self):
        first = Account.from_events(
            [Opened(account_id="a-1"), Tagged(account_id="a-1", tag="b")]
        )
        second = Account.from_events([Opened(account_id="a-2")])

        assert first.codes == ["a", "b"]
        assert second.codes == ["a"]
        assert second.limits == {"daily": 5}

    def test_an_in_place_change_in_an_apply_method_is_kept(self):
        live = Account._create_new()
        live.raise_(Opened(account_id=live.id))
        live.raise_(Tagged(account_id=live.id, tag="b"))
        replayed = Account.from_events(live._events)

        for account in (live, replayed):
            assert (account.tags, account.labels) == (["b"], {"b"})
            assert account.settings == {"b": 1}
            assert account.notes == []

    def test_live_creation_and_replay_give_the_same_state(self):
        live = Account._create_new()
        live.raise_(Opened(account_id=live.id))

        assert live.retries == 3
        assert Account.from_events(live._events).to_dict() == live.to_dict()


def _next_number() -> int:
    calls.append("factory")
    return len(calls)


class InvoiceIssued(Event, part_of="Invoice"):
    invoice_id = Identifier(required=True)
    number: int | None = None


class Invoice(Aggregate, event_sourced=True):
    number: int = field(default_factory=_next_number)
    placed_on: datetime.date = field(default_factory=datetime.date.today)

    @apply
    def issued(self, event: InvoiceIssued) -> None:
        self.id = event.invoice_id
        if event.number is not None:
            self.number = event.number
            self.placed_on = datetime.date(2030, 1, 2)


class TestFactories:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        _register(test_domain, Invoice, InvoiceIssued)

    def test_a_field_factory_never_runs(self):
        invoice = Invoice.from_events([InvoiceIssued(invoice_id="i-1", number=7)])

        assert (invoice.number, invoice.placed_on) == (7, datetime.date(2030, 1, 2))
        assert calls == []

    def test_one_error_names_every_factory_field_that_no_event_set(self):
        with pytest.raises(ValidationError) as exc:
            Invoice.from_events([InvoiceIssued(invoice_id="i-1")])

        assert exc.value.messages == {
            "number": [AFTER_REPLAY],
            "placed_on": [AFTER_REPLAY],
        }
        assert calls == []


def test_the_identity_function_never_runs(test_domain):
    def next_identity():
        calls.append("identity")
        return str(uuid4())

    class TicketOpened(Event, part_of="Ticket"):
        code = String(required=True)

    class Ticket(Aggregate, event_sourced=True):
        code: str = auto(identifier=True, max_length=50)

        @apply
        def opened(self, event: TicketOpened) -> None:
            self.code = event.code

    test_domain.config["identity_strategy"] = "function"
    test_domain._identity_function = next_identity
    _register(test_domain, Ticket, TicketOpened)

    Ticket()
    assert calls == ["identity"], "the constructor must call the identity function"
    calls.clear()
    event = TicketOpened(code="T-1")

    assert Ticket.from_events([event]).code == "T-1"
    assert calls == []


def test_an_auto_field_that_no_event_sets_is_refused(test_domain):
    class TicketOpened(Event, part_of="Ticket"):
        ticket_id = Identifier(required=True)

    class Ticket(Aggregate, event_sourced=True):
        serial: str = auto()

        @apply
        def opened(self, event: TicketOpened) -> None:
            self.id = event.ticket_id

    _register(test_domain, Ticket, TicketOpened)

    with pytest.raises(ValidationError) as exc:
        Ticket.from_events([TicketOpened(ticket_id="t-1")])
    assert exc.value.messages == {"serial": [AFTER_REPLAY]}


class CartOpened(Event, part_of="Cart"):
    cart_id = Identifier(required=True)


class LimitSet(Event, part_of="Cart"):
    cart_id = Identifier(required=True)
    limit: int


class LineAdded(Event, part_of="Cart"):
    cart_id = Identifier(required=True)
    quantity: int


class Line(Entity, part_of="Cart"):
    quantity: int

    @invariant.post
    def is_not_too_large(self):
        calls.append("line")
        if self.quantity > 100:
            raise ValidationError({"quantity": ["is too large"]})


class Cart(Aggregate, event_sourced=True):
    limit: int = 10
    lines = HasMany(Line)

    @invariant.pre
    def count_pre(self):
        calls.append("pre")

    @invariant.post
    def holds_at_least_the_minimum(self):
        calls.append("post")
        if self.limit < 5:
            raise ValidationError({"limit": ["is below 5"]})

    @apply
    def opened(self, event: CartOpened) -> None:
        self.id = event.cart_id

    @apply
    def limit_set(self, event: LimitSet) -> None:
        self.limit = event.limit

    @apply
    def line_added(self, event: LineAdded) -> None:
        self.add_lines(Line(quantity=event.quantity))


def _cart_events(*limits):
    return [
        CartOpened(cart_id="c-1"),
        *(LimitSet(cart_id="c-1", limit=limit) for limit in limits),
    ]


class TestInvariants:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        _register(test_domain, Cart, Line, CartOpened, LimitSet, LineAdded)

    def test_a_post_invariant_runs_once_and_a_pre_invariant_never(self):
        cart = Cart.from_events(_cart_events(6, 7))

        assert cart.limit == 7
        assert calls == ["post"]

    def test_a_state_that_a_later_event_repairs_is_accepted(self):
        cart = Cart.from_events(_cart_events(1, 8))

        assert (cart.limit, cart._version) == (8, 2)

    def test_a_final_state_that_breaks_a_post_invariant_raises(self):
        with pytest.raises(ValidationError) as exc:
            Cart.from_events(_cart_events(8, 1))
        assert exc.value.messages == {"limit": ["is below 5"]}

    def test_a_final_state_that_breaks_a_child_invariant_raises(self, monkeypatch):
        events = [CartOpened(cart_id="c-1"), LineAdded(cart_id="c-1", quantity=50)]
        assert Cart.from_events(events).lines[0].quantity == 50

        # The rule gets stricter after the events were stored, and the handler
        # changes the child without a check of its own.
        def add_large_line(self, event):
            self.add_lines(Line(quantity=1))
            self.lines[0].quantity = 500

        key = next(k for k in Cart._projections if k.endswith("LineAdded"))
        monkeypatch.setitem(Cart._projections, key, {add_large_line})

        with pytest.raises(ValidationError) as exc:
            Cart.from_events(events)
        assert exc.value.messages["quantity"] == ["is too large"]

    def test_the_checks_are_on_after_a_rebuild(self):
        cart = Cart.from_events(_cart_events())
        calls.clear()
        cart.raise_(LimitSet(cart_id="c-1", limit=6))
        assert calls == ["pre", "post"]

        with pytest.raises(ValidationError) as exc:
            cart.raise_(LimitSet(cart_id="c-1", limit=1))
        assert exc.value.messages == {"limit": ["is below 5"]}

    def test_a_child_field_that_fails_its_check_raises(self, monkeypatch):
        def add_untyped_line(self, event):
            self.add_lines(Line(quantity=1))
            self.lines[0].__dict__["quantity"] = "many"

        key = next(k for k in Cart._projections if k.endswith("LineAdded"))
        monkeypatch.setitem(Cart._projections, key, {add_untyped_line})

        with pytest.raises(ValidationError) as exc:
            Cart.from_events(
                [CartOpened(cart_id="c-1"), LineAdded(cart_id="c-1", quantity=1)]
            )
        assert set(exc.value.messages) == {"quantity"}

    def test_an_assignment_that_the_field_refuses_raises(self, monkeypatch):
        def set_text(self, event):
            self.limit = "many"

        key = next(k for k in Cart._projections if k.endswith("LimitSet"))
        monkeypatch.setitem(Cart._projections, key, {set_text})

        with pytest.raises(ValidationError) as exc:
            Cart.from_events(_cart_events(6))
        assert set(exc.value.messages) == {"limit"}


class ShipmentBooked(Event, part_of="Shipment"):
    shipment_id = Identifier(required=True)
    carrier_id = Identifier()
    depot_id = Identifier()
    city = String()
    label = String()


class Carrier(Aggregate):
    name = String()


class Depot(Aggregate):
    name = String()


class Parcel(Entity, part_of="Shipment"):
    carrier = Reference(Carrier, required=True)


class Label(Entity, part_of="Shipment"):
    text: str


class Shipment(Aggregate, event_sourced=True):
    carrier = Reference(Carrier, required=True)
    depot = Reference(Depot)
    origin = ValueObjectField(Address, required=True)
    label: Label
    parcels = HasMany(Parcel)
    placed_at: datetime.datetime = timestamp(on="create")

    @apply
    def booked(self, event: ShipmentBooked) -> None:
        self.id = event.shipment_id
        self.depot_id = event.depot_id
        if event.carrier_id:
            self.carrier_id = event.carrier_id
            self.add_parcels(Parcel(carrier_id=event.carrier_id))
        if event.city:
            self.origin = Address(city=event.city)
        if event.label:
            self.label = Label(text=event.label)


class VisitLogged(Event, part_of="Visit"):
    visit_id = Identifier(required=True)
    customer_id = Identifier()


class Customer(Aggregate):
    name = String()


class Visit(Aggregate, event_sourced=True):
    customer_id = Identifier(default="walk-in")
    customer = Reference(Customer)

    @apply
    def logged(self, event: VisitLogged) -> None:
        self.id = event.visit_id
        if event.customer_id:
            self.customer_id = event.customer_id


class TestDeclaredLinkWithADefault:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        _register(test_domain, Customer, Visit, VisitLogged)

    def test_the_link_starts_with_its_default(self):
        visit = Visit.from_events([VisitLogged(visit_id="v-1")])

        assert visit.customer_id == Visit(id="v-1").customer_id == "walk-in"

    def test_an_event_can_replace_the_default(self):
        visit = Visit.from_events([VisitLogged(visit_id="v-1", customer_id="c-1")])

        assert visit.customer_id == "c-1"

    def test_the_default_fills_a_required_reference(self, test_domain):
        class OrderPlaced(Event, part_of="Order"):
            order_id = Identifier(required=True)

        class Order(Aggregate, event_sourced=True):
            customer_id = Identifier(default="walk-in")
            customer = Reference(Customer, required=True)

            @apply
            def placed(self, event: OrderPlaced) -> None:
                self.id = event.order_id

        _register(test_domain, Order, OrderPlaced)
        order = Order._create_new(id="o-1")

        order.raise_(OrderPlaced(order_id="o-1"))

        assert order.customer_id == "walk-in"
        assert Order.from_events(order._events).customer_id == "walk-in"


class TestLinksValueObjectsAndChildren:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        _register(
            test_domain,
            Address,
            Carrier,
            Depot,
            Shipment,
            Parcel,
            Label,
            ShipmentBooked,
        )

    def test_required_links_that_the_events_set_are_accepted(self):
        shipment = Shipment.from_events(
            [
                ShipmentBooked(
                    shipment_id="s-1", carrier_id="c-1", city="Pune", label="L"
                )
            ]
        )

        assert (shipment.carrier_id, shipment.depot_id) == ("c-1", None)
        assert [parcel.carrier_id for parcel in shipment.parcels] == ["c-1"]
        assert (shipment.origin.city, shipment.label.text) == ("Pune", "L")

    def test_a_link_a_value_object_and_a_child_left_unset_are_refused(self):
        with pytest.raises(ValidationError) as exc:
            Shipment.from_events([ShipmentBooked(shipment_id="s-1")])

        assert exc.value.messages == {
            "carrier": [AFTER_REPLAY],
            "origin": [AFTER_REPLAY],
            "label": [AFTER_REPLAY],
        }

    def test_a_time_field_takes_the_time_of_the_event(self):
        event = ShipmentBooked(
            shipment_id="s-1", carrier_id="c-1", city="Pune", label="L"
        )

        shipment = Shipment.from_events([event])

        assert event._metadata.headers.time is not None
        assert shipment.placed_at == event._metadata.headers.time


def test_a_class_with_its_own_from_dict_is_rebuilt(test_domain):
    class BoxPacked(Event, part_of="Box"):
        box_id = Identifier(required=True)

    class Box(Aggregate, event_sourced=True):
        size: int = 2

        @classmethod
        def from_dict(cls, data):
            raise AssertionError("a rebuild must not call the application's from_dict")

        @apply
        def packed(self, event: BoxPacked) -> None:
            self.id = event.box_id

    _register(test_domain, Box, BoxPacked)

    box = Box.from_events([BoxPacked(box_id="b-1")])

    assert (box.id, box.size) == ("b-1", 2)


def test_fields_that_accept_none_may_stay_unset(test_domain):
    type Nickname = str | None

    class PersonAdded(Event, part_of="Person"):
        person_id = Identifier(required=True)

    class Profile(Entity, part_of="Person"):
        bio: str

    class Person(Aggregate, event_sourced=True):
        name: str | None
        nickname: Nickname
        email = String()
        address = ValueObjectField(Address)
        addresses = ValueObjectList(content_type=ValueObjectField(Address))
        profile = HasOne(Profile)

        @apply
        def added(self, event: PersonAdded) -> None:
            self.id = event.person_id

    _register(test_domain, Address, Person, Profile, PersonAdded)

    person = Person.from_events([PersonAdded(person_id="p-1")])

    assert person.id == "p-1"
    assert (person.name, person.nickname, person.addresses) == (None, None, None)
    assert (person.email, person.address, person.profile) == (None, None, None)
    assert person.to_dict()["addresses"] is None


class Unequal:
    """A value whose ``==`` raises, as the ``==`` of some array types does."""

    def __eq__(self, other):
        raise RuntimeError("cannot compare")

    __hash__ = None


def test_values_that_cannot_be_compared_count_as_different():
    assert _same_value(Unequal(), Unequal()) is False
    assert _same_value("a", "a") is True


def test_a_default_passes_through_the_field_validators(test_domain):
    class PageAdded(Event, part_of="Page"):
        page_id = Identifier(required=True)

    class Page(Aggregate, event_sourced=True):
        slug: str = "Home"

        @field_validator("slug")
        @classmethod
        def lower(cls, value):
            return value.lower()

        @apply
        def added(self, event: PageAdded) -> None:
            self.id = event.page_id

    _register(test_domain, Page, PageAdded)

    page = Page.from_events([PageAdded(page_id="p-1")])

    assert page.slug == Page(id="p-1").slug == "home"


def test_a_default_passes_through_the_v1_style_validators(test_domain):
    class PageAdded(Event, part_of="Page"):
        page_id = Identifier(required=True)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")

        class Page(Aggregate, event_sourced=True):
            slug: str = "Home"
            title: str = " Welcome "

            @validator("slug")
            def lower(cls, value):
                return value.lower()

            @validator("title", pre=True)
            def strip(cls, value):
                return value.strip()

            @apply
            def added(self, event: PageAdded) -> None:
                self.id = event.page_id

        _register(test_domain, Page, PageAdded)

    page = Page.from_events([PageAdded(page_id="p-1")])

    assert (page.slug, page.title) == ("home", "Welcome")
    assert page.to_dict() == {**Page(id="p-1").to_dict(), "_version": 0}


def test_a_default_converts_beside_a_root_validator_and_a_shared_value_object(
    test_domain,
):
    class PageAdded(Event, part_of="Page"):
        page_id = Identifier(required=True)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")

        class Page(Aggregate, event_sourced=True):
            price: Decimal = field(default="1.50", precision=5, scale=2)
            sent_from: Address = Address(city="Pune")
            sent_to: Address | None = None

            @root_validator(pre=True)
            def unchanged(cls, values):
                return values

            @apply
            def added(self, event: PageAdded) -> None:
                self.id = event.page_id

        _register(test_domain, Address, Page, PageAdded)

    page = Page.from_events([PageAdded(page_id="p-1")])

    assert page.__dict__["price"] == Decimal("1.50")
    assert (page.sent_from, page.sent_to) == (Address(city="Pune"), None)


def test_a_field_named_like_a_pydantic_method_converts_without_a_warning(test_domain):
    class FormAdded(Event, part_of="Form"):
        form_id = Identifier(required=True)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")

        class Form(Aggregate, event_sourced=True):
            schema: Decimal = field(default="1.50", precision=5, scale=2)

            @apply
            def added(self, event: FormAdded) -> None:
                self.id = event.form_id

        _register(test_domain, Form, FormAdded)

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        form = Form.from_events([FormAdded(form_id="f-1")])

    assert form.__dict__["schema"] == Decimal("1.50")


class TestDefaultThatFailsItsOwnCheck:
    @pytest.fixture
    def coupon(self, test_domain):
        class CouponIssued(Event, part_of="Coupon"):
            coupon_id = Identifier(required=True)
            code = String()

        class Coupon(Aggregate, event_sourced=True):
            code: str = "none"

            @field_validator("code")
            @classmethod
            def is_a_code(cls, value):
                if not value.startswith("C-"):
                    raise ValueError("must start with C-")
                return value

            @apply
            def issued(self, event: CouponIssued) -> None:
                self.id = event.coupon_id
                if event.code:
                    self.code = event.code

        _register(test_domain, Coupon, CouponIssued)
        return Coupon, CouponIssued

    def test_an_event_can_replace_it(self, coupon):
        coupon_cls, issued = coupon

        rebuilt = coupon_cls.from_events([issued(coupon_id="c-1", code="C-9")])

        assert rebuilt.code == "C-9"

    def test_it_is_refused_when_no_event_replaces_it(self, coupon):
        coupon_cls, issued = coupon

        with pytest.raises(ValidationError) as exc:
            coupon_cls.from_events([issued(coupon_id="c-1")])

        assert set(exc.value.messages) == {"code"}


@pytest.mark.parametrize("given", ["Home Page ", "Home & Page"])
def test_a_default_of_a_string_is_sanitized_as_the_constructor_does(test_domain, given):
    class PageAdded(Event, part_of="Page"):
        page_id = Identifier(required=True)

    class Page(Aggregate, event_sourced=True):
        title = String(default=given, sanitize=True)
        slug: str = "Home"

        @field_validator("*")
        @classmethod
        def trim(cls, value):
            return value.strip() if isinstance(value, str) else value

        @field_validator("slug")
        @classmethod
        def lower(cls, value):
            return value.lower()

        @apply
        def added(self, event: PageAdded) -> None:
            self.id = event.page_id

    _register(test_domain, Page, PageAdded)

    page = Page.from_events([PageAdded(page_id="p-1")])
    built = Page(id="p-1")

    assert built.title != given
    assert (page.title, page.slug) == (built.title, built.slug)


def test_a_validator_that_raises_another_error_on_a_default_is_not_fatal(test_domain):
    class CouponIssued(Event, part_of="Coupon"):
        coupon_id = Identifier(required=True)

    class Coupon(Aggregate, event_sourced=True):
        code: str = "none"

        @field_validator("code")
        @classmethod
        def is_a_code(cls, value):
            if value == "none":
                raise RuntimeError("validator failed")
            return value

        @apply
        def issued(self, event: CouponIssued) -> None:
            self.id = event.coupon_id
            self.code = "C-1"

    _register(test_domain, Coupon, CouponIssued)

    assert Coupon.from_events([CouponIssued(coupon_id="c-1")]).code == "C-1"


class Place(ValueObject):
    city: str


class PlaceAbroad(Place):
    country: str


class Trip(ValueObject):
    start: Place


class Step(Entity, part_of="Route"):
    name: str


class TimedStep(Step, part_of="Route"):
    minutes: int = 5


def _mixed_places() -> set[Place]:
    """Return enough places that the set's order differs from the order of their JSON text."""
    names = [f"city-{number}" for number in range(10)]
    return {Place(city=name) for name in names} | {
        PlaceAbroad(city=name, country="IN") for name in names
    }


class RoutePlanned(Event, part_of="Route"):
    route_id = Identifier(required=True)


class Route(Aggregate, event_sourced=True):
    origin: Place | None = None
    target = ValueObjectField(Place)
    trip: Trip | None = None
    stops: list[Place] = field(default_factory=list)
    named: dict[str, Place] = field(default_factory=dict)
    visited: set[Place] = field(default_factory=set)
    legs = List(content_type=List(content_type=ValueObjectField(Place)))
    steps = HasMany(Step)
    last = HasOne(Step)

    @apply
    def planned(self, event: RoutePlanned) -> None:
        self.id = event.route_id
        abroad = PlaceAbroad(city="Pune", country="IN")
        self.origin = abroad
        self.target = PlaceAbroad(city="Pune", country="IN")
        self.trip = Trip(start=abroad)
        self.stops = [Place(city="Goa"), abroad]
        self.named = {"home": abroad}
        self.visited = _mixed_places()
        self.legs = [[Place(city="Goa"), abroad], []]
        self.add_steps(Step(id="s-1", name="walk"))
        self.add_steps(TimedStep(id="s-2", name="ride"))
        self.last = TimedStep(id="s-3", name="rest")


class TestObjectsOfASubclass:
    """A field takes an instance of a subclass, so a rebuild accepts one too."""

    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        _register(
            test_domain,
            Place,
            PlaceAbroad,
            Trip,
            Route,
            Step,
            TimedStep,
            RoutePlanned,
        )

    def test_they_keep_the_values_the_subclass_adds(self, test_domain):
        route = Route._create_new(id="r-1")
        route.raise_(RoutePlanned(route_id="r-1"))
        repo = test_domain.repository_for(Route)
        repo.add(route)

        loaded = repo.get("r-1")

        abroad = {"city": "Pune", "country": "IN"}
        assert loaded.origin.to_dict() == loaded.target.to_dict() == abroad
        assert loaded.trip.start.to_dict() == abroad
        assert [type(stop) for stop in loaded.stops] == [Place, PlaceAbroad]
        assert loaded.named["home"].country == "IN"
        assert loaded.visited == _mixed_places()
        assert [[type(stop) for stop in leg] for leg in loaded.legs] == [
            [Place, PlaceAbroad],
            [],
        ]
        assert [type(step) for step in loaded.steps] == [Step, TimedStep]
        assert loaded.last.minutes == 5

    @pytest.mark.parametrize(
        ("read", "key"),
        [
            (lambda route: (route.steps[1], "minutes"), "minutes"),
            (lambda route: (route.last, "minutes"), "last.minutes"),
            (lambda route: (route.target, "country"), "target.country"),
            (lambda route: (route.legs[0][1], "country"), "country"),
        ],
        ids=["child in a list", "single child", "value object", "nested list"],
    )
    def test_a_value_that_the_subclass_refuses_raises(self, monkeypatch, read, key):
        handler_key = next(iter(Route._projections))
        [planned] = Route._projections[handler_key]

        def break_value(route, event):
            planned(route, event)
            held, name = read(route)
            held.__dict__[name] = ["many"]

        monkeypatch.setitem(Route._projections, handler_key, {break_value})

        with pytest.raises(ValidationError) as exc:
            Route.from_events([RoutePlanned(route_id="r-1")])

        assert set(exc.value.messages) == {key}
