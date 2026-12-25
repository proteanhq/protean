"""``from_dict(data, rebuild=True)`` builds an element from its stored values."""

import copy
import datetime
import inspect
from datetime import UTC, timedelta

import pytest
from pydantic import PlainValidator, field_validator, model_validator

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Entity,
    Event,
    EventHandler,
    ProcessManager,
    Projection,
    Q,
    Query,
    ValueObject,
    apply,
    invariant,
)
from protean.core.value_object import value_object_from_entity
from protean.exceptions import ValidationError
from protean.fields import (
    Auto,
    Custom,
    HasMany,
    Identifier,
    String,
    auto,
    field,
    timestamp,
)
from protean.fields import ValueObject as ValueObjectField
from protean.fields.spec import rebuilding
from protean.testing import given
from protean.utils.eventing import Message
from protean.utils.globals import current_domain
from protean.utils.mixins import handle
from tests.shared import FrozenClock, provider_adapter

T1 = datetime.datetime(2026, 3, 1, 9, 30, tzinfo=UTC)
T2 = T1 + timedelta(hours=1)
LATER = T1 + timedelta(days=30)

RUNS: list[str] = []


class Geo(ValueObject):
    lat: float = 0.0
    source: str = field(default="gps", init=False)


class Address(ValueObject):
    street: str
    city: str = "Pune"
    geo: Geo | None = None


class Route(ValueObject):
    stops: list[Geo] = field(default_factory=list)
    named: dict[str, Geo] = field(default_factory=dict)


class Visit(ValueObject):
    label: str
    seen_at: datetime.datetime = timestamp(on="create")


class Branch(ValueObject):
    name: str = field(max_length=5)
    visit = ValueObjectField(Visit)


class Attributes(dict):
    """A ``dict`` subclass."""


def _parse_attributes(value: object) -> Attributes:
    if isinstance(value, Attributes):
        return value
    raise ValueError("is not Attributes")


class Product(ValueObject):
    name: str
    attributes: Attributes = Custom(
        Attributes, validators=[PlainValidator(_parse_attributes)]
    )


class LineItem(Entity):
    sku: str = field(max_length=5)
    checked: bool = field(default=False, init=False)

    def check(self) -> None:
        self.checked = True


class Order(Aggregate):
    name: str = field(max_length=20)
    code: str = field(default="C-1", frozen=True)
    retries: int = 3
    tags: list[str] = field(default_factory=list)
    status: str = field(default="DRAFT", init=False)
    address = ValueObjectField(Address)
    items = HasMany(LineItem)
    placed_at: datetime.datetime = timestamp(on="create")
    updated_at: datetime.datetime = timestamp(on="save")

    def place(self) -> None:
        self.status = "PLACED"


class Invoice(Aggregate):
    amount: int = 1

    @invariant.pre
    def amount_is_never_negative_before_a_change(self) -> None:
        RUNS.append("pre")
        if self.amount < 0:
            raise ValidationError({"amount": ["pre refused"]})

    @invariant.post
    def amount_stays_under_the_limit(self) -> None:
        if self.amount > 100:
            raise ValidationError({"amount": ["is over the limit"]})


class Ticket(Aggregate):
    title: str
    serial: str = auto()
    legacy = Auto()


class Delivery(Aggregate):
    weight: int
    address = ValueObjectField(Address, required=True)


class Label(Entity):
    text: str


class Crate(Aggregate):
    weight: int
    labels: list[Label]


class AccountOpened(Event):
    account_id: Identifier(required=True)
    holder: str
    geo: Geo | None = None


class AccountRenamed(Event):
    account_id: Identifier(required=True)
    holder: str


class VisitLogged(Event, part_of="Account"):
    place: str
    logged_at: datetime.datetime = timestamp(on="create")


class ParcelRequested(Event, part_of="Account"):
    label: str


class Account(Aggregate, event_sourced=True):
    holder: str | None = None
    opened_at: datetime.datetime = timestamp(on="create")

    @classmethod
    def open(cls, holder: str) -> "Account":
        account = cls(holder=holder)
        account.raise_(AccountOpened(account_id=account.id, holder=holder))
        return account

    def rename(self, holder: str) -> None:
        self.raise_(AccountRenamed(account_id=self.id, holder=holder))

    @apply
    def opened(self, event: AccountOpened) -> None:
        self.id = event.account_id
        self.holder = event.holder

    @apply
    def renamed(self, event: AccountRenamed) -> None:
        self.holder = event.holder

    @apply
    def requested(self, event: ParcelRequested) -> None:
        pass


class OpenAccount(Command):
    account_id: Identifier(identifier=True)
    holder: str


received: list[OpenAccount] = []


class AccountCommandHandler(CommandHandler):
    @handle(OpenAccount)
    def open(self, command: OpenAccount) -> None:
        received.append(command)


class OrderSummary(Projection, cache="default"):
    order_id: Identifier(identifier=True)
    total: int = 0
    rank: int = field(default=1, init=False)
    address = ValueObjectField(Address)


class OrderById(Query, part_of="OrderSummary"):
    order_id: str


class Shipping(ProcessManager, stream_categories=["test::order"]):
    order_id: Identifier()

    @handle(AccountOpened, start=True, correlate={"order_id": "account_id"})
    def on_opened(self, event: AccountOpened) -> None:
        pass


class Parcel(Aggregate, fact_events=True):
    label: str
    route: str = field(default="ROAD", init=False)


# Each stored dict that ``ParcelHandler`` rebuilds while it handles an event.
stored: list[tuple[type, dict]] = []
rebuilt_in_handler: list = []


class ParcelHandler(EventHandler, part_of=Account):
    @handle(ParcelRequested)
    def create(self, event: ParcelRequested) -> None:
        current_domain.repository_for(Parcel).add(Parcel(label=event.label))
        rebuilt_in_handler.extend(
            cls.from_dict(data, rebuild=True) for cls, data in stored
        )


class Stamp(Entity):
    mark: str
    serial: str = auto()
    made_at: datetime.datetime = timestamp(on="create")


class Machine(Aggregate, fact_events=True):
    name: str
    serial: str = auto()
    made_at: datetime.datetime = timestamp(on="create")
    stamps: list[Stamp] = field(default_factory=list)


class Ledger(Aggregate, event_sourced=True, fact_events=True):
    name: str
    opened_at: datetime.datetime = timestamp(on="create")


class Tag(ValueObject):
    text: str = field(max_length=3)

    @model_validator(mode="before")
    @classmethod
    def read_the_old_key(cls, values: dict) -> dict:
        values = dict(values)
        if "old" in values:
            values["text"] = values.pop("old")
        return values


class Tagged(Aggregate):
    """A class whose validator iterates the field it checks."""

    size: int = 1
    tags: list[Tag] = field(default_factory=list)

    @field_validator("tags", mode="before")
    @classmethod
    def drop_empty_tags(cls, value: list) -> list:
        return [tag for tag in value if tag]


class Named(Aggregate):
    """A class whose ``__init__`` takes no other keyword."""

    tag = ValueObjectField(Tag)

    def __init__(self, id: str, tag: Tag | None = None, _version: int = -1) -> None:
        super().__init__(id=id, tag=tag, _version=_version)


class OwnTag(ValueObject):
    text: str
    source: str = field(default="typed", init=False)

    @classmethod
    def from_dict(cls, data: dict) -> "OwnTag":
        raise AssertionError("a load calls no from_dict of the class")


class OwnBuilder(Aggregate):
    """A class with a ``from_dict`` of its own, as 0.18 allowed."""

    name: str
    tag = ValueObjectField(OwnTag)

    @classmethod
    def from_dict(cls, data: dict) -> "OwnBuilder":
        raise AssertionError("a load calls no from_dict of the class")


class OwnSummary(Projection, cache="default"):
    summary_id: Identifier(identifier=True)
    total: int = 0

    @classmethod
    def from_dict(cls, data: dict) -> "OwnSummary":
        raise AssertionError("a load calls no from_dict of the class")


class Coin(ValueObject):
    side: str
    source: str = field(default="mint", init=False)
    struck_at: datetime.datetime = timestamp(on="create")

    def __init__(self, **kwargs) -> None:
        if kwargs.get("side") == "copy-refused":
            Coin(side="inner", source="FORGED")
        if kwargs.get("side") == "copy-timed":
            INNER_COINS.append(Coin(side="inner"))
        super().__init__(**kwargs)


INNER_COINS: list[Coin] = []


class Pocket(ValueObject):
    coin: Coin | None = None


class PocketEmptied(Event, part_of="Order"):
    pocket: Pocket | None = None


class Receipt(Aggregate):
    number: str = field(
        identifier=True, max_length=20, error_messages={"required": "needs a number"}
    )


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    RUNS.clear()
    received.clear()
    stored.clear()
    rebuilt_in_handler.clear()
    INNER_COINS.clear()
    for value_object in (Geo, Address, Route, Visit, Branch, Product):
        test_domain.register(value_object)
    test_domain.register(Order)
    test_domain.register(LineItem, part_of=Order)
    test_domain.register(Invoice)
    test_domain.register(Delivery)
    test_domain.register(Crate)
    test_domain.register(Label, part_of=Crate)
    test_domain.register(Ticket)
    test_domain.register(Account)
    for message in (AccountOpened, AccountRenamed, OpenAccount):
        test_domain.register(message, part_of=Account)
    test_domain.register(AccountCommandHandler, part_of=Account)
    test_domain.register(OrderSummary)
    test_domain.register(OrderById)
    test_domain.register(Shipping)
    test_domain.register(Parcel)
    test_domain.register(ParcelRequested)
    test_domain.register(ParcelHandler)
    for value_object in (Tag, OwnTag, Coin, Pocket):
        test_domain.register(value_object)
    for aggregate in (Machine, Ledger, Tagged, Named, OwnBuilder, Receipt):
        test_domain.register(aggregate)
    test_domain.register(Stamp, part_of=Machine)
    test_domain.register(OwnSummary)
    test_domain.register(PocketEmptied)
    test_domain.register(VisitLogged)
    test_domain.config["event_processing"] = "sync"
    test_domain.config["command_processing"] = "sync"
    test_domain.init(traverse=False)
    test_domain.clock = FrozenClock(T1)


def _order(**kwargs) -> Order:
    item = LineItem(sku="A-1")
    item.check()
    order = Order(
        name="Ann",
        address=Address(street="1 Main St", geo=Geo(lat=1.5)),
        items=[item],
        **kwargs,
    )
    order.place()
    return order


@pytest.fixture
def id_calls(test_domain):
    """Count the calls of the domain's identity function."""
    calls: list[str] = []

    def generate() -> str:
        calls.append("call")
        return f"ID-{len(calls)}"

    test_domain.config["identity_strategy"] = "function"
    test_domain._identity_function = generate
    return calls


class TestRoundTrip:
    def test_an_aggregate_tree_equals_its_source(self):
        order = _order()

        rebuilt = Order.from_dict(order.to_dict(), rebuild=True)

        assert rebuilt.to_dict() == order.to_dict()
        assert rebuilt.status == "PLACED"
        assert rebuilt.address == order.address
        assert [(item.id, item.checked) for item in rebuilt.items] == [
            (order.items[0].id, True)
        ]

    def test_a_child_gets_its_parent_link_from_the_aggregate_only(self):
        order = _order()
        assert order.items[0].order_id == order.id

        rebuilt = Order.from_dict(order.to_dict(), rebuild=True)
        alone = LineItem.from_dict(order.items[0].to_dict(), rebuild=True)

        assert rebuilt.items[0].order_id == order.id
        assert alone.order_id is None

    def test_a_sanitizing_field_sanitizes_stored_text(self, test_domain):
        class Note(Aggregate):
            text = String(sanitize=True)

        test_domain.register(Note)
        test_domain.init(traverse=False)

        note = Note.from_dict({"id": "n-1", "text": "a < b"}, rebuild=True)
        again = Note.from_dict(note.to_dict(), rebuild=True)

        assert note.text == "a &lt; b"
        assert again.text == "a &lt; b"

    def test_value_objects_in_a_list_and_a_dict_keep_their_init_false_values(self):
        data = {
            "stops": [{"lat": 1.0, "source": "manual"}],
            "named": {"home": {"lat": 2.0, "source": "import"}},
        }

        route = Route.from_dict(data, rebuild=True)

        assert route.stops[0].source == "manual"
        assert route.named["home"].source == "import"
        assert route.to_dict() == data

    def test_a_stored_record_keeps_its_times_frozen_field_and_version(self, clock_jump):
        data = {
            "id": "ord-1",
            "name": "Ann",
            "code": "C-9",
            "placed_at": T1,
            "updated_at": T2,
            "_version": 3,
        }

        order = Order.from_dict(data, rebuild=True)

        assert (order.placed_at, order.updated_at) == (T1, T2)
        assert order.code == "C-9"
        assert order._version == 3

    def test_an_event_keeps_its_metadata(self):
        account = Account.open("Ann")
        event = account._events[-1]

        rebuilt = type(event).from_dict(event.to_dict(), rebuild=True)

        assert rebuilt._metadata == event._metadata
        assert rebuilt._metadata.headers.id == event._metadata.headers.id
        assert rebuilt.to_dict() == event.to_dict()

    def test_stored_metadata_takes_the_version_of_the_class(self):
        data = AccountOpened(account_id="acc-1", holder="Ann").to_dict()
        data["_metadata"]["domain"].update(version=7, correlation_id="c-1")

        rebuilt = AccountOpened.from_dict(data, rebuild=True)

        assert rebuilt._metadata.domain.version == 1
        assert rebuilt._metadata.domain.correlation_id == "c-1"

    def test_a_metadata_object_is_taken_as_it_is(self):
        event = Account.open("Ann")._events[-1]
        data = {**event.to_dict(), "_metadata": event._metadata}

        assert (
            AccountOpened.from_dict(data, rebuild=True)._metadata.headers
            == event._metadata.headers
        )

    def test_the_input_stays_unchanged_after_a_success(self):
        data = _order().to_dict()
        before = copy.deepcopy(data)

        Order.from_dict(data, rebuild=True)

        assert data == before

    def test_the_input_stays_unchanged_after_a_failure(self):
        data = _order().to_dict()
        data["items"][0]["sku"] = "TOO-LONG"
        del data["placed_at"]
        before = copy.deepcopy(data)

        with pytest.raises(ValidationError):
            Order.from_dict(data, rebuild=True)

        assert data == before

    def test_a_cached_projection_equals_the_added_one(self, test_domain):
        cache = test_domain.cache_for(OrderSummary)
        summary = OrderSummary(
            order_id="ord-1",
            total=40,
            address=Address(street="1 Main St", geo=Geo(lat=1.5)),
        )
        summary.rank = 7

        cache.add(summary)
        cached = cache.get(cache.key_for(OrderSummary, "ord-1"))

        assert cached.to_dict() == summary.to_dict()
        assert cached.rank == 7
        assert cached.address == summary.address


@pytest.fixture
def clock_jump(test_domain):
    """Move the domain clock far past the stored times."""
    test_domain.clock = FrozenClock(LATER)


class TestKeys:
    @pytest.mark.parametrize("key", ["_owner", "_root", "_expected_version"])
    def test_an_aggregate_refuses_other_underscore_keys(self, key):
        with pytest.raises(ValidationError) as exc:
            Order.from_dict({**_order().to_dict(), key: 1}, rebuild=True)

        assert list(exc.value.messages) == [key]

    def test_an_event_refuses_an_expected_version(self):
        event = Account.open("Ann")._events[-1]

        with pytest.raises(ValidationError) as exc:
            AccountOpened.from_dict(
                {**event.to_dict(), "_expected_version": 1}, rebuild=True
            )

        assert list(exc.value.messages) == ["_expected_version"]

    def test_a_child_entity_refuses_a_version(self):
        with pytest.raises(ValidationError) as exc:
            LineItem.from_dict({"id": "i-1", "sku": "A", "_version": 1}, rebuild=True)

        assert list(exc.value.messages) == ["_version"]

    @pytest.mark.parametrize("version", ["3", 3.0, True])
    def test_a_version_that_is_not_an_int_is_refused(self, version):
        data = {**_order().to_dict(), "_version": version}

        with pytest.raises(ValidationError) as exc:
            Order.from_dict(data, rebuild=True)

        assert exc.value.messages == {"_version": ["Input should be of type int"]}

    def test_create_mode_refuses_every_stored_key(self):
        order = {"name": "Ann", "status": "PLACED", "_version": 3}
        event = Account.open("Ann")._events[-1].to_dict()

        with pytest.raises(ValidationError) as order_error:
            Order.from_dict(order)
        with pytest.raises(ValidationError) as event_error:
            AccountOpened.from_dict(event)

        assert set(order_error.value.messages) == {"status", "_version"}
        assert list(event_error.value.messages) == ["_metadata"]

    @pytest.mark.parametrize(
        "element",
        [
            Order,
            LineItem,
            Address,
            AccountOpened,
            OpenAccount,
            OrderSummary,
            OrderById,
            Shipping,
        ],
        ids=lambda element: element.__name__,
    )
    def test_rebuild_is_keyword_only(self, element):
        with pytest.raises(TypeError, match="positional argument"):
            element.from_dict({}, True)

        rebuild = inspect.signature(element.from_dict).parameters["rebuild"]
        assert rebuild.kind is inspect.Parameter.KEYWORD_ONLY
        assert rebuild.default is False


class TestAbsentFields:
    def test_a_constant_and_a_factory_default_are_filled(self):
        data = _order().to_dict()
        del data["retries"], data["tags"]

        order = Order.from_dict(data, rebuild=True)

        assert order.retries == 3
        assert order.tags == []

    def test_the_identifier_is_required(self):
        data = _order().to_dict()
        del data["id"]

        with pytest.raises(ValidationError) as exc:
            Order.from_dict(data, rebuild=True)

        assert exc.value.messages == {"id": ["is required"]}

    def test_the_identifier_of_a_child_is_required(self):
        data = _order().to_dict()
        del data["items"][0]["id"]

        with pytest.raises(ValidationError) as exc:
            Order.from_dict(data, rebuild=True)

        assert exc.value.messages == {"id": ["is required"]}

    @pytest.mark.parametrize("name", ["placed_at", "updated_at"])
    def test_a_time_field_is_required(self, name):
        data = _order().to_dict()
        del data[name]

        with pytest.raises(ValidationError) as exc:
            Order.from_dict(data, rebuild=True)

        assert exc.value.messages == {name: ["is required"]}

    def test_a_time_field_of_an_event_sourced_aggregate_stays_unset(self):
        account = Account.from_dict({"id": "acc-1", "holder": "Ann"}, rebuild=True)

        assert account.to_dict()["opened_at"] is None

    def test_a_required_value_object_accepts_none_and_no_absent_key(self):
        delivery = Delivery.from_dict(
            {"id": "d-1", "weight": 1, "address": None}, rebuild=True
        )

        with pytest.raises(ValidationError) as exc:
            Delivery.from_dict(delivery.to_dict(), rebuild=True)

        assert delivery.address is None
        assert exc.value.messages == {"address": ["is required"]}

    def test_a_required_value_object_that_holds_none_adds_no_error_to_a_failed_check(
        self,
    ):
        with pytest.raises(ValidationError) as exc:
            Delivery.from_dict(
                {"id": "d-1", "weight": "heavy", "address": None}, rebuild=True
            )

        assert list(exc.value.messages) == ["weight"]

    def test_create_mode_reports_a_required_value_object_with_a_failed_check(self):
        with pytest.raises(ValidationError) as exc:
            Delivery.from_dict({"weight": "heavy", "address": None})

        assert set(exc.value.messages) == {"weight", "address"}

    def test_a_required_child_list_is_required(self):
        with pytest.raises(ValidationError) as exc:
            Crate.from_dict({"id": "c-1", "weight": 1}, rebuild=True)

        assert exc.value.messages == {"labels": ["is required"]}

    def test_absent_metadata_is_built_with_the_current_time(self, test_domain):
        test_domain.clock = FrozenClock(LATER)

        event = AccountOpened.from_dict(
            {"account_id": "acc-1", "holder": "Ann"}, rebuild=True
        )

        assert event._metadata.headers.time == LATER

    def test_a_required_auto_field_is_required_and_an_optional_one_is_none(self):
        data = Ticket(title="t").to_dict()
        del data["serial"], data["legacy"]

        with pytest.raises(ValidationError) as exc:
            Ticket.from_dict(data, rebuild=True)
        ticket = Ticket.from_dict({**data, "serial": "S-1"}, rebuild=True)

        assert exc.value.messages == {"serial": ["is required"]}
        assert ticket.serial == "S-1"
        assert ticket.legacy is None

    def test_one_error_holds_the_failures_of_the_whole_tree(self):
        data = _order().to_dict()
        del data["placed_at"]
        data["_owner"] = "x"
        data["name"] = "n" * 21
        data["items"][0]["sku"] = "TOO-LONG"

        with pytest.raises(ValidationError) as exc:
            Order.from_dict(data, rebuild=True)

        assert set(exc.value.messages) == {"placed_at", "_owner", "name", "sku"}


class TestNoIdentityIsGenerated:
    def test_a_repository_load_calls_no_identity_function(self, test_domain, id_calls):
        order = _order()
        repo = test_domain.repository_for(Order)
        repo.add(order)
        before = len(id_calls)
        assert before > 0

        loaded = repo.get(order.id)

        assert loaded.id == order.id
        assert loaded.items[0].id == order.items[0].id
        assert len(id_calls) == before

    @pytest.mark.parametrize(
        "data",
        [
            {"title": "t", "serial": "S-1"},
            {"id": "t-1", "title": "t"},
            {"id": "t-1", "serial": "S-1"},
            {"title": "t", "serial": "S-1", "_owner": "x"},
        ],
        ids=["no-identifier", "no-auto", "no-title", "refused-key"],
    )
    def test_a_failing_build_calls_no_identity_function(self, id_calls, data):
        with pytest.raises(ValidationError):
            Ticket.from_dict(data, rebuild=True)

        assert id_calls == []


class TestInvariants:
    def test_a_load_runs_no_pre_invariant(self, test_domain):
        repo = test_domain.repository_for(Invoice)
        repo.add(Invoice(id="inv-1"))
        _tamper(test_domain, Invoice, "inv-1", amount=-1)
        RUNS.clear()

        invoice = repo.get("inv-1")

        assert invoice.amount == -1
        assert RUNS == []
        with pytest.raises(ValidationError) as exc:
            invoice.amount = 5
        assert exc.value.messages == {"amount": ["pre refused"]}
        assert RUNS == ["pre"]

    def test_a_broken_post_invariant_raises(self):
        with pytest.raises(ValidationError) as exc:
            Invoice.from_dict({"id": "inv-1", "amount": 101}, rebuild=True)

        assert exc.value.messages == {"amount": ["is over the limit"]}


def _tamper(domain, element, identifier, **values):
    """Write ``values`` over a row of the memory store."""
    schema = domain.repository_for(element)._dao.schema_name
    provider_adapter(domain)._databases[schema][identifier].update(values)


class TestReplace:
    def test_a_dict_for_an_embedded_value_object_gets_the_clock_time(self):
        branch = Branch(name="A", visit=Visit(label="first", seen_at=T2))

        copied = branch.replace(visit={"label": "second"})

        assert copied.visit.label == "second"
        assert copied.visit.seen_at == T1

    def test_a_retained_embedded_value_object_keeps_its_time(self, test_domain):
        branch = Branch(name="A", visit=Visit(label="first"))
        test_domain.clock = FrozenClock(LATER)

        assert branch.replace(name="B").visit.seen_at == T1

    def test_one_error_holds_a_nested_and_an_outer_failure(self):
        branch = Branch(name="A", visit=Visit(label="first"))

        with pytest.raises(ValidationError) as exc:
            branch.replace(name="TOO-LONG", visit={"label": None})

        assert set(exc.value.messages) == {"name", "visit.label"}


class TestLiveMessages:
    def test_raise_sets_the_expected_version_and_new_metadata(self):
        account = Account.open("Ann")
        account.rename("Bob")
        first, second = account._events

        assert second._expected_version == first._expected_version + 1
        assert second._metadata.headers.id != first._metadata.headers.id

    def test_an_enriched_command_reaches_the_handler(self, test_domain):
        test_domain.register_command_enricher(lambda command: {"tenant": "t-1"})

        test_domain.process(OpenAccount(account_id="acc-1", holder="Ann"))

        assert len(received) == 1
        assert received[0]._metadata.extensions["tenant"] == "t-1"

    def test_given_seeds_the_second_event_after_the_first(self, test_domain):
        opened = AccountOpened(account_id="acc-1", holder="Ann")
        renamed = AccountRenamed(account_id="acc-1", holder="Bob")

        given(Account, opened, renamed).process(
            OpenAccount(account_id="acc-1", holder="Ann")
        )

        seeded = test_domain.event_store.read("test::account-acc-1")
        assert [message.data["holder"] for message in seeded] == ["Ann", "Bob"]
        assert seeded[1].metadata.domain.expected_version == 0
        assert seeded[1].metadata.headers.id == "test::account-acc-1-2"


class TestFactEvents:
    def test_a_fact_event_raised_in_a_handler_carries_the_lineage(self, test_domain):
        account = Account.open("Ann")
        account.raise_(ParcelRequested(label="Box"))

        test_domain.repository_for(Account).add(account)

        messages = test_domain.event_store.read("$all")
        [cause] = [m for m in messages if "ParcelRequested" in m.metadata.headers.type]
        facts = [m for m in messages if "ParcelFactEvent" in m.metadata.headers.type]
        assert len(facts) == 1
        assert facts[0].data["label"] == "Box"
        assert facts[0].data["route"] == "ROAD"
        assert facts[0].metadata.domain.correlation_id == (
            cause.metadata.domain.correlation_id
        )
        assert facts[0].metadata.domain.causation_id == cause.metadata.headers.id


class TestCustomContainers:
    def test_replace_keeps_a_value_of_a_dict_subclass(self):
        product = Product(name="A", attributes=Attributes(size=1))

        copied = product.replace(name="B")

        assert copied.name == "B"
        assert type(copied.attributes) is Attributes
        assert copied.attributes == {"size": 1}


class TestFactEventFields:
    """A fact event class copies its fields from the aggregate, and holds the same rules."""

    def test_absent_generated_values_are_required(self, id_calls):
        fact_event = Machine._fact_event_cls

        with pytest.raises(ValidationError) as exc:
            fact_event.from_dict({"name": "M"}, rebuild=True)

        assert exc.value.messages == {
            "id": ["is required"],
            "serial": ["is required"],
            "made_at": ["is required"],
        }
        assert id_calls == []

    def test_absent_generated_values_of_a_child_are_required(self, id_calls):
        data = {
            "id": "m-1",
            "name": "M",
            "serial": "S",
            "made_at": T1,
            "stamps": [{"id": "s-1", "mark": "A"}],
        }

        with pytest.raises(ValidationError) as exc:
            Machine._fact_event_cls.from_dict(data, rebuild=True)

        assert exc.value.messages == {
            "serial": ["is required"],
            "made_at": ["is required"],
        }
        assert id_calls == []

    def test_a_time_field_of_an_event_sourced_aggregate_stays_unset(self):
        event = Ledger._fact_event_cls.from_dict(
            {"id": "l-1", "name": "L"}, rebuild=True
        )

        assert event.opened_at is None

    def test_a_save_raises_a_fact_event_with_every_value(self, test_domain):
        machine = Machine(name="M", stamps=[Stamp(mark="A")])

        test_domain.repository_for(Machine).add(machine)

        [fact] = [
            message
            for message in test_domain.event_store.read("$all")
            if "MachineFactEvent" in message.metadata.headers.type
        ]
        assert fact.data["serial"] == machine.serial
        assert fact.data["stamps"][0]["serial"] == machine.stamps[0].serial


class TestStoredLineage:
    def test_a_rebuild_inside_a_handler_keeps_the_stored_lineage(self, test_domain):
        messages = [
            AccountOpened(account_id="acc-9", holder="Zed"),
            OpenAccount(account_id="acc-9", holder="Zed"),
            Parcel._fact_event_cls(id="p-9", label="Old", route="RAIL"),
        ]
        for message in messages:
            data = message.to_dict()
            data["_metadata"]["domain"].update(
                correlation_id="old-correlation",
                causation_id="old-cause",
                origin_stream="old::stream-1",
            )
            stored.append((type(message), data))
        account = Account.open("Ann")
        account.raise_(ParcelRequested(label="Box"))

        test_domain.repository_for(Account).add(account)

        assert [type(message) for message in rebuilt_in_handler] == [
            cls for cls, _ in stored
        ]
        for message in rebuilt_in_handler:
            lineage = message._metadata.domain
            assert lineage.correlation_id == "old-correlation"
            assert lineage.causation_id == "old-cause"
            assert lineage.origin_stream == "old::stream-1"

    @pytest.mark.parametrize("value", ["text", 3, ["a"]])
    def test_metadata_of_the_wrong_type_is_refused(self, value):
        with pytest.raises(ValidationError) as exc:
            AccountOpened.from_dict(
                {"account_id": "a", "holder": "Ann", "_metadata": value}, rebuild=True
            )

        assert exc.value.messages == {"_metadata": ["Input should be of type Metadata"]}

    def test_metadata_of_none_counts_as_absent(self, test_domain):
        event = AccountOpened.from_dict(
            {"account_id": "a", "holder": "Ann", "_metadata": None}, rebuild=True
        )

        assert event._metadata.headers.time == T1


class TestFailuresInTheClassesOwnCode:
    """The error found first is raised when the class's own code fails on the rest."""

    @pytest.mark.parametrize("rebuild", [True, False], ids=["rebuild", "create"])
    def test_a_validator_that_iterates_its_input(self, rebuild):
        data = {"tags": [{"text": "LONG"}]}
        if rebuild:
            data["id"] = "t-1"

        with pytest.raises(ValidationError) as exc:
            Tagged.from_dict(data, rebuild=rebuild)

        assert exc.value.messages == {
            "text": ["String should have at most 3 characters"]
        }

    def test_the_other_failures_are_still_collected(self):
        with pytest.raises(ValidationError) as exc:
            Tagged.from_dict(
                {"id": "t-1", "size": "big", "tags": [{"text": "LONG"}]}, rebuild=True
            )

        assert set(exc.value.messages) == {"text", "size"}

    @pytest.mark.parametrize("rebuild", [True, False], ids=["rebuild", "create"])
    def test_an_initializer_with_named_parameters(self, rebuild):
        with pytest.raises(ValidationError) as exc:
            Named.from_dict({"id": "n-1", "tag": {"text": "LONG"}}, rebuild=rebuild)

        assert exc.value.messages == {
            "tag.text": ["String should have at most 3 characters"]
        }

    def test_an_initializer_with_named_parameters_loads_valid_data(self):
        named = Named.from_dict(
            {"id": "n-1", "tag": {"text": "ok"}, "_version": 2}, rebuild=True
        )

        assert named.tag == Tag(text="ok")
        assert named._version == 2

    def test_a_value_object_maps_an_old_key_in_its_own_validator(self):
        tagged = Tagged.from_dict({"id": "t-1", "tags": [{"old": "ok"}]}, rebuild=True)

        assert tagged.tags == [Tag(text="ok")]


class TestClassesWithTheirOwnFromDict:
    def test_a_repository_load_builds_the_element(self, test_domain):
        repo = test_domain.repository_for(OwnBuilder)
        repo.add(OwnBuilder(id="o-1", name="Ann", tag=OwnTag(text="t")))

        loaded = repo.get("o-1")

        assert loaded.name == "Ann"
        assert loaded.tag == OwnTag(text="t")

    def test_a_claim_builds_the_element(self, test_domain):
        repo = test_domain.repository_for(OwnBuilder)
        repo.add(OwnBuilder(id="o-1", name="Ann", tag=OwnTag(text="t")))

        [claimed] = repo._dao.claim(Q(name="Ann"), {"name": "Bob"}, limit=1)

        assert claimed.name == "Bob"
        assert claimed.tag == OwnTag(text="t")

    def test_a_cache_read_builds_the_projection(self, test_domain):
        cache = test_domain.cache_for(OwnSummary)
        cache.add(OwnSummary(summary_id="s-1", total=4))
        key = cache.key_for(OwnSummary, "s-1")

        assert cache.get(key).total == 4
        assert [
            item.total for item in cache._get_all(cache.pattern_for(OwnSummary))
        ] == [4]


class TestOneInstanceIsExempt:
    def test_replace_refuses_the_field_on_another_object_of_the_class(self):
        with pytest.raises(TypeError, match="Coin\\(\\) got field `source`"):
            Coin(side="head").replace(side="copy-refused")

    def test_replace_fills_the_time_of_another_object_of_the_class(self):
        coin = Coin(side="head").replace(side="copy-timed")

        assert coin.side == "copy-timed"
        assert [inner.struck_at for inner in INNER_COINS] == [T1]

    def test_a_stored_event_keeps_a_value_two_levels_deep(self, test_domain):
        coin = Coin.from_dict(
            {"side": "head", "source": "STORED", "struck_at": T2}, rebuild=True
        )
        order = _order()
        order.raise_(PocketEmptied(pocket=Pocket(coin=coin)))
        message = Message.from_domain_object(order._events[-1])

        event = message.to_domain_object()

        assert event.pocket.coin.source == "STORED"
        assert event.pocket.coin.struck_at == T2


class TestOtherStoredValues:
    def test_a_none_time_of_an_event_sourced_aggregate_stays_unset(self):
        account = Account.from_dict(
            {"id": "acc-1", "holder": "Ann", "opened_at": None}, rebuild=True
        )

        assert account.to_dict()["opened_at"] is None

    def test_an_absent_time_of_its_event_is_required(self):
        with pytest.raises(ValidationError) as exc:
            Visit.from_dict({"label": "a"}, rebuild=True)
        with pytest.raises(ValidationError) as event_error:
            VisitLogged.from_dict({"place": "a"}, rebuild=True)

        assert exc.value.messages == {"seen_at": ["is required"]}
        assert event_error.value.messages == {"logged_at": ["is required"]}

    def test_a_version_of_none_counts_as_absent(self):
        data = {**_order().to_dict(), "_version": None}

        assert Order.from_dict(data, rebuild=True)._version == -1

    def test_one_child_dict_on_a_list_field_is_built(self):
        data = _order().to_dict()
        [item] = data["items"]
        data["items"] = item

        order = Order.from_dict(data, rebuild=True)

        assert [(child.id, child.checked) for child in order.items] == [
            (item["id"], True)
        ]

        del item["id"]
        with pytest.raises(ValidationError) as exc:
            Order.from_dict({**data, "items": item}, rebuild=True)
        assert exc.value.messages == {"id": ["is required"]}

    def test_create_mode_inside_a_rebuild_refuses_stored_values(self):
        with rebuilding():
            with pytest.raises(ValidationError) as exc:
                Geo.from_dict({"source": "manual"})
            visit = Visit.from_dict({"label": "a"})

        assert list(exc.value.messages) == ["source"]
        assert visit.seen_at == T1

    def test_the_text_for_a_required_identifier_is_used(self):
        with pytest.raises(ValidationError) as exc:
            Receipt.from_dict({}, rebuild=True)

        assert exc.value.messages == {"number": ["needs a number"]}


class TestFromValueObject:
    def test_a_supplied_identifier_is_kept(self, id_calls):
        source = LineItem(id="i-1", sku="A")
        id_calls.clear()

        item = LineItem.from_value_object(
            value_object_from_entity(LineItem)(**source.to_dict())
        )

        assert item.id == "i-1"
        assert id_calls == []
