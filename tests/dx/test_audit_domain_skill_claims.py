"""The ``audit-domain`` skill's page on undeclared rules states what Protean does.

``undeclared-rules.md`` tells an auditor which declaration holds which rule. Each
behaviour test here covers a statement of that page. When one fails after a
framework change, the page has to change too.
"""

import re
from enum import Enum
from pathlib import Path
from uuid import uuid4

import pytest

from protean import (
    Aggregate,
    Entity,
    Event,
    EventHandler,
    ProcessManager,
    Projection,
    Projector,
    Subscriber,
    atomic_change,
    dx,
    invariant,
)
from protean.core.aggregate import apply
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    ValidationError,
)
from protean.fields import auto, field

SKILL_DIR = Path(str(dx.pack_files())) / dx.SKILLS_DIR / "audit-domain"

FROZEN = "is frozen and cannot be changed"


# --- The category list and its links


def _section(text: str, heading: str) -> str:
    """Return the body of the section ``heading`` opens, up to the next heading."""
    match = re.search(
        rf"^{re.escape(heading)}\n(.*?)(?=^#|\Z)", text, re.MULTILINE | re.DOTALL
    )
    assert match, f"no section {heading!r}"
    return match.group(1)


@pytest.mark.no_test_domain
def test_step_3_counts_every_category():
    text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    numbers = [int(n) for n in re.findall(r"^### (\d+)\. ", text, re.MULTILINE)]
    assert numbers, "found no numbered category"
    assert numbers == list(range(1, len(numbers) + 1))

    step = _section(text, "### Step 3: Scan each file")
    assert re.findall(r"all (\d+) detection categories", step) == [str(len(numbers))]
    assert re.findall(r"\(1-(\d+) from above\)", step) == [str(len(numbers))]


@pytest.mark.no_test_domain
@pytest.mark.parametrize(
    "page, heading, target",
    [
        (
            "SKILL.md",
            "### 12. Undeclared business rule",
            "references/undeclared-rules.md",
        ),
        (
            "references/detection-heuristics.md",
            "## 12. Undeclared Business Rule",
            "undeclared-rules.md",
        ),
    ],
)
def test_category_12_links_the_page(page, heading, target):
    path = SKILL_DIR / page
    section = _section(path.read_text(encoding="utf-8"), heading)

    assert f"]({target})" in section
    assert (path.parent / target).is_file()


# --- Status transitions


class OrderStatus(Enum):
    PENDING = "PENDING"
    PAID = "PAID"
    CANCELLED = "CANCELLED"


TRANSITIONS = {
    OrderStatus.PENDING: [OrderStatus.PAID, OrderStatus.CANCELLED],
    OrderStatus.PAID: [OrderStatus.CANCELLED],
}


class Ticket(Aggregate):
    status: OrderStatus = field(default=OrderStatus.PENDING, transitions=TRANSITIONS)


class Reminder(Aggregate):
    status: OrderStatus = field(
        default=OrderStatus.PENDING,
        transitions={OrderStatus.PENDING: [OrderStatus.PENDING, OrderStatus.PAID]},
    )


def test_a_plain_assignment_of_the_same_status_is_refused(test_domain):
    test_domain.register(Ticket)
    test_domain.init(traverse=False)
    ticket = Ticket()

    with pytest.raises(ValidationError) as exc:
        ticket.status = OrderStatus.PENDING

    assert "status" in exc.value.messages


def test_the_same_status_passes_inside_atomic_change(test_domain):
    test_domain.register(Ticket)
    test_domain.init(traverse=False)
    ticket = Ticket()

    with atomic_change(ticket):
        ticket.status = OrderStatus.PENDING

    assert ticket.status == OrderStatus.PENDING


def test_the_same_status_passes_when_it_is_its_own_target(test_domain):
    test_domain.register(Reminder)
    test_domain.init(traverse=False)
    reminder = Reminder()

    reminder.status = OrderStatus.PENDING

    assert reminder.status == OrderStatus.PENDING


# --- An event-sourced order: transitions, frozen fields and a new invariant


class OrderPlaced(Event, part_of="Order"):
    order_id: str
    channel: str
    amount: int


class OrderMoved(Event, part_of="Order"):
    order_id: str
    status: str


class ParcelMoved(Event, part_of="Order"):
    order_id: str
    status: str


class Order(Aggregate, event_sourced=True):
    order_id: str = auto(identifier=True)
    channel: str | None = field(default=None, frozen=True)
    amount: int = 0
    status: OrderStatus = field(default=OrderStatus.PENDING, transitions=TRANSITIONS)
    parcels: list["Parcel"] = field(default_factory=list)

    @classmethod
    def place(cls, amount: int = 10) -> "Order":
        order_id = str(uuid4())
        order = cls._create_new(order_id=order_id)
        order.raise_(OrderPlaced(order_id=order_id, channel="web", amount=amount))
        return order

    def move(self, status: OrderStatus) -> None:
        self.raise_(OrderMoved(order_id=self.order_id, status=status.value))

    def move_parcel(self, status: OrderStatus) -> None:
        self.raise_(ParcelMoved(order_id=self.order_id, status=status.value))

    @invariant.post
    def amount_is_within_the_limit(self):
        if AMOUNT_LIMIT["value"] is not None and self.amount > AMOUNT_LIMIT["value"]:
            raise ValidationError({"amount": ["is above the limit"]})

    @apply
    def placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id
        self.channel = event.channel
        self.amount = event.amount
        self.status = OrderStatus.PENDING.value
        self.parcels.append(Parcel())

    @apply
    def moved(self, event: OrderMoved) -> None:
        self.status = event.status

    @apply
    def parcel_moved(self, event: ParcelMoved) -> None:
        self.parcels[0].status = event.status


class Parcel(Entity, part_of=Order):
    status: OrderStatus = field(default=OrderStatus.PENDING, transitions=TRANSITIONS)


# ``None`` stands for the version of ``Order`` before the invariant was added.
AMOUNT_LIMIT: dict[str, int | None] = {"value": None}


@pytest.fixture
def event_sourced_order(test_domain):
    for element in (Order, Parcel, OrderPlaced, OrderMoved, ParcelMoved):
        test_domain.register(element)
    test_domain.init(traverse=False)


@pytest.mark.usefixtures("event_sourced_order")
def test_a_repeated_cancellation_raises_a_second_event():
    order = Order.place()
    order.move(OrderStatus.CANCELLED)
    order.move(OrderStatus.CANCELLED)

    assert order.status == OrderStatus.CANCELLED
    assert [type(event).__name__ for event in order._events] == [
        "OrderPlaced",
        "OrderMoved",
        "OrderMoved",
    ]


@pytest.mark.usefixtures("event_sourced_order")
def test_an_apply_method_cannot_move_an_aggregate_against_its_map():
    order = Order.place()
    order.move(OrderStatus.CANCELLED)

    with pytest.raises(ValidationError) as exc:
        order.move(OrderStatus.PAID)

    assert "status" in exc.value.messages


@pytest.mark.usefixtures("event_sourced_order")
def test_an_apply_method_cannot_move_an_entity_against_its_map():
    order = Order.place()
    order.move_parcel(OrderStatus.CANCELLED)
    assert order.parcels[0].status == OrderStatus.CANCELLED

    with pytest.raises(ValidationError) as exc:
        order.move_parcel(OrderStatus.PAID)

    assert "status" in exc.value.messages


@pytest.mark.usefixtures("event_sourced_order")
def test_only_an_apply_method_writes_a_frozen_field():
    order = Order.place()
    assert order.channel == "web"

    with pytest.raises(IncorrectUsageError):
        order.channel = "store"

    assert order.channel == "web"


@pytest.mark.usefixtures("event_sourced_order")
def test_a_new_invariant_stops_a_stored_aggregate_from_loading(
    test_domain, monkeypatch
):
    repository = test_domain.repository_for(Order)
    small, large = Order.place(amount=10), Order.place(amount=500)
    repository.add(small)
    repository.add(large)
    assert repository.get(large.order_id).amount == 500

    monkeypatch.setitem(AMOUNT_LIMIT, "value", 100)

    assert repository.get(small.order_id).amount == 10
    with pytest.raises(ValidationError) as exc:
        repository.get(large.order_id)
    assert exc.value.messages == {"amount": ["is above the limit"]}


# --- Frozen fields


class Invoice(Aggregate):
    number: str | None = field(default=None, max_length=20, frozen=True)
    lines: list["InvoiceLine"] = field(default_factory=list)


class InvoiceLine(Entity, part_of=Invoice):
    sku: str = field(max_length=20, frozen=True)


class Receipt(Aggregate):
    lines: list["ReceiptLine"] = field(default_factory=list, frozen=True)


class ReceiptLine(Entity, part_of=Receipt):
    sku: str = field(max_length=20)


@pytest.fixture
def invoices(test_domain):
    for element in (Invoice, InvoiceLine, Receipt, ReceiptLine):
        test_domain.register(element)
    test_domain.init(traverse=False)


@pytest.mark.usefixtures("invoices")
def test_a_frozen_field_refuses_a_first_value_over_none():
    invoice = Invoice()

    with pytest.raises(ValidationError) as exc:
        invoice.number = "INV-1"

    assert exc.value.messages == {"number": [FROZEN]}
    assert invoice.number is None


@pytest.mark.usefixtures("invoices")
def test_an_entity_with_a_frozen_field_can_be_removed():
    line = InvoiceLine(sku="A-1")
    invoice = Invoice(lines=[line])

    with pytest.raises(ValidationError) as exc:
        line.sku = "B-2"
    assert exc.value.messages == {"sku": [FROZEN]}

    invoice.lines.remove(line)

    assert invoice.lines == []


@pytest.mark.usefixtures("invoices")
@pytest.mark.parametrize(
    "change",
    [
        lambda lines: lines.append(ReceiptLine(sku="B-2")),
        lambda lines: lines.remove(lines[0]),
    ],
    ids=["append", "remove"],
)
def test_a_frozen_list_refuses_an_added_and_a_removed_entity(change):
    line = ReceiptLine(sku="A-1")
    receipt = Receipt(lines=[line])

    with pytest.raises(ValidationError) as exc:
        change(receipt.lines)

    assert exc.value.messages == {"lines": [FROZEN]}
    assert receipt.lines == [line]


# --- Unique fields


def test_a_state_stored_aggregate_takes_a_unique_field(test_domain):
    class Customer(Aggregate):
        email: str = field(max_length=100, unique=True)

    test_domain.register(Customer)
    test_domain.init(traverse=False)
    repository = test_domain.repository_for(Customer)
    repository.add(Customer(email="ada@example.com"))

    with pytest.raises(ValidationError) as exc:
        repository.add(Customer(email="ada@example.com"))

    assert "email" in exc.value.messages


def test_a_unique_str_field_needs_a_max_length(test_domain):
    class Customer(Aggregate):
        email: str = field(unique=True)

    with pytest.raises(IncorrectUsageError, match="max_length"):
        test_domain.register(Customer)
        test_domain.init(traverse=False)


def test_an_event_sourced_aggregate_refuses_a_unique_field(test_domain):
    class Customer(Aggregate, event_sourced=True):
        email: str = field(max_length=100, unique=True)

    with pytest.raises(IncorrectUsageError, match="event-sourced"):
        test_domain.register(Customer)
        test_domain.init(traverse=False)


def test_an_entity_of_an_event_sourced_aggregate_refuses_a_unique_field(test_domain):
    class Customer(Aggregate, event_sourced=True):
        cards: list["Card"] = field(default_factory=list)

    class Card(Entity, part_of=Customer):
        token: str = field(max_length=100, unique=True)

    with pytest.raises(IncorrectUsageError, match="event-sourced"):
        test_domain.register(Customer)
        test_domain.register(Card)
        test_domain.init(traverse=False)


# --- The idempotent option


class Sales(Projection):
    sales_id: str = field(identifier=True, max_length=50)


def test_a_subscriber_and_a_projector_accept_idempotent(test_domain):
    class PaymentSubscriber(Subscriber, stream="payments", idempotent=True):
        def __call__(self, payload: dict) -> None:
            pass

    class SalesProjector(
        Projector, projector_for=Sales, aggregates=[Ticket], idempotent=True
    ):
        pass

    for element in (Ticket, Sales, PaymentSubscriber, SalesProjector):
        test_domain.register(element)
    test_domain.init(traverse=False)

    assert PaymentSubscriber.meta_.idempotent is True
    assert SalesProjector.meta_.idempotent is True


def test_an_event_handler_refuses_idempotent(test_domain):
    with pytest.raises(ConfigurationError, match="idempotent"):

        class TicketEventHandler(EventHandler, part_of=Ticket, idempotent=True):
            pass

        test_domain.register(TicketEventHandler)


def test_a_process_manager_refuses_idempotent(test_domain):
    with pytest.raises(ConfigurationError, match="idempotent"):

        class TicketProcess(
            ProcessManager, stream_categories=["test::ticket"], idempotent=True
        ):
            pass

        test_domain.register(TicketProcess)


# --- Invariants and atomic_change


class Booking(Aggregate):
    first_day: int = 1
    last_day: int = 2

    @invariant.post
    def days_are_in_order(self):
        if self.first_day > self.last_day:
            raise ValidationError({"last_day": ["is before the first day"]})


class Account(Aggregate):
    closed: bool = False
    reason: str | None = field(default=None, max_length=50)

    @invariant.pre
    def closed_account_does_not_change(self):
        if self.closed:
            raise ValidationError({"_entity": ["Account is closed"]})


def test_a_post_invariant_runs_after_each_assignment(test_domain):
    test_domain.register(Booking)
    test_domain.init(traverse=False)

    with pytest.raises(ValidationError) as exc:
        Booking().first_day = 5
    assert exc.value.messages == {"last_day": ["is before the first day"]}

    booking = Booking()
    with atomic_change(booking):
        booking.first_day = 5
        booking.last_day = 6
    assert (booking.first_day, booking.last_day) == (5, 6)


def test_a_pre_invariant_refuses_the_assignment_after_the_closing_one(test_domain):
    test_domain.register(Account)
    test_domain.init(traverse=False)

    account = Account()
    account.closed = True
    with pytest.raises(ValidationError) as exc:
        account.reason = "Requested"
    assert exc.value.messages == {"_entity": ["Account is closed"]}

    account = Account()
    with atomic_change(account):
        account.closed = True
        account.reason = "Requested"
    assert (account.closed, account.reason) == (True, "Requested")
