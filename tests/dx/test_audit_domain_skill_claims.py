"""The ``audit-domain`` skill's page on undeclared rules states what Protean does.

``undeclared-rules.md`` tells an auditor which declaration holds which rule. The
behaviour tests here cover that page's statements. When one fails after a framework
change, check whether the page has to change too.
"""

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from enum import Enum
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Entity,
    Event,
    EventHandler,
    ProcessManager,
    Projection,
    Projector,
    Subscriber,
    ValueObject,
    atomic_change,
    dx,
    handle,
    invariant,
)
from protean.core.aggregate import apply
from protean.core.projector import on
from protean.domain import Domain, Processing
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    InsufficientDataError,
    ValidationError,
)
from protean.fields import auto, field
from protean.ir.builder import IRBuilder
from protean.utils.consume_idempotency import (
    cleanup_processed_messages,
    dispatch_to_subscriber,
)
from protean.utils.eventing import Message
from protean.utils.globals import current_domain
from protean.utils.reflection import declared_fields
from tests.shared import FrozenClock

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


def test_transitions_refuses_a_str_annotation(test_domain):
    with pytest.raises(IncorrectUsageError, match="transitions"):

        class Parcel(Aggregate):
            status: str = field(
                default="PENDING", max_length=20, transitions={"PENDING": ["PAID"]}
            )

        test_domain.register(Parcel)
        test_domain.init(traverse=False)


def test_an_object_can_be_created_in_any_status(test_domain):
    test_domain.register(Ticket)
    test_domain.init(traverse=False)

    assert Ticket(status=OrderStatus.CANCELLED).status == OrderStatus.CANCELLED


def test_atomic_change_checks_only_the_first_and_the_last_status(test_domain):
    test_domain.register(Ticket)
    test_domain.init(traverse=False)

    ticket = Ticket(status=OrderStatus.PAID)
    with pytest.raises(ValidationError):
        ticket.status = OrderStatus.PENDING

    with atomic_change(ticket):
        ticket.status = OrderStatus.PENDING
        ticket.status = OrderStatus.CANCELLED

    assert ticket.status == OrderStatus.CANCELLED


# --- An event-sourced order: transitions, frozen fields and a new invariant


class OrderPlaced(Event, part_of="Order"):
    order_id: str
    channel: str
    amount: int


class OrderMoved(Event, part_of="Order"):
    order_id: str
    status: str


class ChannelCorrected(Event, part_of="Order"):
    order_id: str
    channel: str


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

    def correct_channel(self, channel: str) -> None:
        self.raise_(ChannelCorrected(order_id=self.order_id, channel=channel))

    def move_parcel(self, status: OrderStatus) -> None:
        self.raise_(ParcelMoved(order_id=self.order_id, status=status.value))

    @invariant.post
    def amount_is_within_the_limit(self):
        if AMOUNT_LIMIT["value"] is not None and self.amount > AMOUNT_LIMIT["value"]:
            raise ValidationError({"amount": ["is above the limit"]})

    @invariant.pre
    def amount_was_within_the_limit(self):
        if PRE_LIMIT["value"] is not None and self.amount > PRE_LIMIT["value"]:
            raise ValidationError({"amount": ["was above the limit"]})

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
    def channel_corrected(self, event: ChannelCorrected) -> None:
        self.channel = event.channel

    @apply
    def parcel_moved(self, event: ParcelMoved) -> None:
        self.parcels[0].status = event.status


class Parcel(Entity, part_of=Order):
    status: OrderStatus = field(default=OrderStatus.PENDING, transitions=TRANSITIONS)


# ``None`` stands for the version of ``Order`` before the invariant was added.
AMOUNT_LIMIT: dict[str, int | None] = {"value": None}
PRE_LIMIT: dict[str, int | None] = {"value": None}


@pytest.fixture
def event_sourced_order(test_domain):
    for element in (
        Order,
        Parcel,
        OrderPlaced,
        OrderMoved,
        ChannelCorrected,
        ParcelMoved,
    ):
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
def test_an_apply_method_can_write_a_frozen_field():
    assert declared_fields(Order)["channel"].frozen is True
    order = Order.place()
    assert order.channel == "web"

    order.correct_channel("store")

    assert order.channel == "store"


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


@pytest.mark.usefixtures("event_sourced_order")
def test_a_new_invariant_stops_an_aggregate_with_a_snapshot_from_loading(
    test_domain, monkeypatch
):
    repository = test_domain.repository_for(Order)
    order = Order.place(amount=500)
    repository.add(order)
    assert test_domain.create_snapshot(Order, order.order_id) is True
    assert repository.get(order.order_id).amount == 500

    monkeypatch.setitem(AMOUNT_LIMIT, "value", 100)

    with pytest.raises(ValidationError) as exc:
        repository.get(order.order_id)
    assert exc.value.messages == {"amount": ["is above the limit"]}


@pytest.mark.usefixtures("event_sourced_order")
def test_a_new_pre_invariant_does_not_run_on_load(test_domain, monkeypatch):
    repository = test_domain.repository_for(Order)
    order = Order.place(amount=500)
    repository.add(order)

    monkeypatch.setitem(PRE_LIMIT, "value", 100)

    loaded = repository.get(order.order_id)
    assert loaded.amount == 500
    with pytest.raises(ValidationError) as exc:
        loaded.move(OrderStatus.PAID)
    assert exc.value.messages == {"amount": ["was above the limit"]}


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


class Passport(Aggregate):
    photo: "Photo" = field(frozen=True)


class Photo(Entity, part_of=Passport):
    url: str = field(max_length=100)


@pytest.fixture
def invoices(test_domain):
    for element in (Invoice, InvoiceLine, Receipt, ReceiptLine, Passport, Photo):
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


@pytest.mark.usefixtures("invoices")
def test_a_frozen_entity_field_refuses_the_removal_of_its_entity():
    photo = Photo(url="a.png")
    passport = Passport(photo=photo)

    with pytest.raises(ValidationError) as exc:
        passport.photo = None

    assert exc.value.messages == {"photo": [FROZEN]}
    assert passport.photo == photo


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


def test_a_changed_unique_field_is_not_checked_on_the_memory_database(test_domain):
    class Customer(Aggregate):
        email: str = field(max_length=100, unique=True)

    test_domain.config["databases"]["default"] = {"provider": "memory"}
    test_domain.register(Customer)
    test_domain.init(traverse=False)
    repository = test_domain.repository_for(Customer)
    repository.add(Customer(email="ada@example.com"))
    grace = Customer(email="grace@example.com")
    repository.add(grace)

    loaded = repository.get(grace.id)
    loaded.email = "ada@example.com"
    repository.add(loaded)

    assert repository.get(grace.id).email == "ada@example.com"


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


class TicketSold(Event, part_of=Ticket):
    ticket_id: str


class Sales(Projection):
    sales_id: str = field(identifier=True, max_length=50)


class CachedSales(Projection, cache="default"):
    sales_id: str = field(identifier=True, max_length=50)


class UnmanagedSales(Projection, database="unmanaged"):
    sales_id: str = field(identifier=True, max_length=50)


class SalesProjector(
    Projector, projector_for=Sales, aggregates=[Ticket], idempotent=True
):
    runs: list[str] = []

    @on(TicketSold)
    def count_sale(self, event: TicketSold) -> None:
        self.runs.append(event.ticket_id)


class CachedSalesProjector(
    Projector, projector_for=CachedSales, aggregates=[Ticket], idempotent=True
):
    runs: list[str] = []

    @on(TicketSold)
    def count_sale(self, event: TicketSold) -> None:
        self.runs.append(event.ticket_id)


class UnmanagedSalesProjector(
    Projector, projector_for=UnmanagedSales, aggregates=[Ticket], idempotent=True
):
    runs: list[str] = []

    @on(TicketSold)
    def count_sale(self, event: TicketSold) -> None:
        self.runs.append(event.ticket_id)


class PaymentSubscriber(Subscriber, stream="payments", idempotent=True):
    payments: list[int] = []

    def __call__(self, payload: dict) -> None:
        self.payments.append(payload["amount"])


UNMANAGED = {"provider": "memory", "managed": False}


@pytest.fixture
def idempotent_consumers(test_domain, monkeypatch):
    monkeypatch.setattr(PaymentSubscriber, "payments", [])
    monkeypatch.setattr(SalesProjector, "runs", [])
    monkeypatch.setattr(CachedSalesProjector, "runs", [])
    monkeypatch.setattr(UnmanagedSalesProjector, "runs", [])
    test_domain.config["databases"]["default"] = {"provider": "memory"}
    test_domain.config["databases"]["unmanaged"] = UNMANAGED
    for element in (
        Ticket,
        TicketSold,
        Sales,
        CachedSales,
        UnmanagedSales,
        SalesProjector,
        CachedSalesProjector,
        UnmanagedSalesProjector,
        PaymentSubscriber,
    ):
        test_domain.register(element)
    test_domain.init(traverse=False)
    test_domain.config["message_processing"] = Processing.SYNC.value


@pytest.mark.usefixtures("idempotent_consumers")
def test_an_idempotent_subscriber_skips_a_second_delivery(test_domain):
    payload = {"amount": 10, "metadata": {"headers": {"id": "payment-1"}}}

    test_domain.brokers["default"].publish("payments", payload)
    test_domain.brokers["default"].publish("payments", payload)

    assert PaymentSubscriber.payments == [10]


@pytest.mark.usefixtures("idempotent_consumers")
def test_a_failed_delivery_repeats_an_effect_outside_the_database(
    test_domain, monkeypatch
):
    charges: list[int] = []

    def charge_and_fail_once(self, payload: dict) -> None:
        current_domain.repository_for(Ticket).add(Ticket())
        charges.append(payload["amount"])
        if len(charges) == 1:
            raise RuntimeError("the process stopped")

    monkeypatch.setattr(PaymentSubscriber, "__call__", charge_and_fail_once)
    payload = {"amount": 10, "metadata": {"headers": {"id": "payment-1"}}}

    with pytest.raises(RuntimeError, match="the process stopped"):
        dispatch_to_subscriber(PaymentSubscriber, payload)
    dispatch_to_subscriber(PaymentSubscriber, payload)

    assert charges == [10, 10]
    assert test_domain.repository_for(Ticket).query.all().total == 1


@pytest.mark.usefixtures("idempotent_consumers")
def test_two_overlapping_deliveries_both_write_on_the_memory_database(
    test_domain, monkeypatch
):
    both_running = Barrier(2, timeout=10)

    def save_ticket(self, payload: dict) -> None:
        both_running.wait()
        current_domain.repository_for(Ticket).add(Ticket())

    monkeypatch.setattr(PaymentSubscriber, "__call__", save_ticket)
    payload = {"amount": 10, "metadata": {"headers": {"id": "payment-1"}}}

    def deliver() -> None:
        with test_domain.domain_context():
            dispatch_to_subscriber(PaymentSubscriber, payload)

    with ThreadPoolExecutor(max_workers=2) as pool:
        for delivery in [pool.submit(deliver) for _ in range(2)]:
            delivery.result()

    assert test_domain.repository_for(Ticket).query.all().total == 2


@pytest.mark.usefixtures("idempotent_consumers")
@pytest.mark.parametrize("days, runs", [(6, 1), (8, 2)])
def test_a_cleanup_lets_a_message_older_than_seven_days_run_again(
    test_domain, days, runs
):
    clock = FrozenClock(datetime.now(UTC))
    test_domain.clock = clock
    payload = {"amount": 10, "metadata": {"headers": {"id": "payment-1"}}}
    test_domain.brokers["default"].publish("payments", payload)

    clock.advance(timedelta(days=days))
    cleanup_processed_messages(test_domain)
    test_domain.brokers["default"].publish("payments", payload)

    assert PaymentSubscriber.payments == [10] * runs


@pytest.mark.usefixtures("idempotent_consumers")
def test_an_idempotent_subscriber_refuses_a_payload_without_an_id(test_domain):
    with pytest.raises(InsufficientDataError):
        test_domain.brokers["default"].publish("payments", {"amount": 10})

    assert PaymentSubscriber.payments == []


@pytest.mark.usefixtures("idempotent_consumers")
@pytest.mark.parametrize(
    "projector, runs",
    [(SalesProjector, 1), (CachedSalesProjector, 2), (UnmanagedSalesProjector, 2)],
    ids=["managed-database", "cache", "unmanaged-database"],
)
def test_an_idempotent_projector_skips_a_second_delivery_only_on_a_managed_database(
    projector, runs
):
    ticket = Ticket()
    ticket.raise_(TicketSold(ticket_id=ticket.id))
    message = Message.from_domain_object(ticket._events[0])

    projector._handle(message)
    projector._handle(message)

    assert projector.runs == [ticket.id] * runs


@pytest.mark.usefixtures("idempotent_consumers")
def test_an_idempotent_projector_runs_on_every_delivery_of_an_event_without_an_id():
    event = TicketSold(ticket_id="ticket-1")
    assert event._metadata.headers.id is None

    SalesProjector().count_sale(event)
    SalesProjector().count_sale(event)

    assert SalesProjector.runs == ["ticket-1", "ticket-1"]


def test_an_idempotent_subscriber_needs_a_managed_database(test_domain):
    test_domain.config["databases"]["default"] = UNMANAGED
    test_domain.register(PaymentSubscriber)

    with pytest.raises(ConfigurationError, match="managed"):
        test_domain.init(traverse=False)


class OpenLedger(Command, part_of="Ledger"):
    ledger_id: str = field(identifier=True, max_length=50)


class LedgerOpened(Event, part_of="Ledger"):
    ledger_id: str


class Ledger(Aggregate, event_sourced=True):
    ledger_id: str = field(identifier=True, max_length=50)

    @apply
    def opened(self, event: LedgerOpened) -> None:
        self.ledger_id = event.ledger_id


class LedgerCommandHandler(CommandHandler, part_of=Ledger):
    @handle(OpenLedger)
    def open_ledger(self, command: OpenLedger) -> None:
        ledger = Ledger._create_new(ledger_id=command.ledger_id)
        ledger.raise_(LedgerOpened(ledger_id=command.ledger_id))
        current_domain.repository_for(Ledger).add(ledger)


class LedgerSubscriber(Subscriber, stream="ledgers", idempotent=True):
    def __call__(self, payload: dict) -> None:
        current_domain.process(
            OpenLedger(ledger_id=payload["ledger_id"]), asynchronous=False
        )


class DirectLedgerSubscriber(Subscriber, stream="ledgers", idempotent=True):
    def __call__(self, payload: dict) -> None:
        ledger = Ledger._create_new(ledger_id=payload["ledger_id"])
        ledger.raise_(LedgerOpened(ledger_id=payload["ledger_id"]))
        current_domain.repository_for(Ledger).add(ledger)


@pytest.mark.parametrize(
    "subscriber", [LedgerSubscriber, DirectLedgerSubscriber], ids=["command", "direct"]
)
def test_an_idempotent_subscriber_cannot_save_an_event_sourced_aggregate(
    test_domain, subscriber
):
    test_domain.config["databases"]["default"] = {"provider": "memory"}
    for element in (
        Ledger,
        OpenLedger,
        LedgerOpened,
        LedgerCommandHandler,
        subscriber,
    ):
        test_domain.register(element)
    test_domain.init(traverse=False)
    test_domain.config["message_processing"] = Processing.SYNC.value
    payload = {"ledger_id": "ledger-1", "metadata": {"headers": {"id": "message-1"}}}

    with pytest.raises(IncorrectUsageError, match="processed-message marker"):
        test_domain.brokers["default"].publish("ledgers", payload)


@pytest.mark.no_test_domain
def test_the_ir_omits_idempotent():
    def ir_with(idempotent: bool) -> dict:
        class RefundSubscriber(Subscriber, stream="refunds", idempotent=idempotent):
            def __call__(self, payload: dict) -> None:
                pass

        class TotalsProjector(
            Projector, projector_for=Sales, aggregates=[Ticket], idempotent=idempotent
        ):
            pass

        domain = Domain(name="Sales")
        for element in (Ticket, Sales, RefundSubscriber, TotalsProjector):
            domain.register(element)
        domain.init(traverse=False)
        assert RefundSubscriber.meta_.idempotent is idempotent
        ir = IRBuilder(domain).build()
        domain.close()
        return ir

    declared, undeclared = ir_with(True), ir_with(False)

    assert "RefundSubscriber" in str(declared)
    assert "TotalsProjector" in str(declared)
    assert declared["checksum"] == undeclared["checksum"]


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


class Shipment(Aggregate):
    carrier: str | None = field(default=None, max_length=50)
    legs: list["Leg"] = field(default_factory=list)

    def reschedule(self, leg: "Leg", departs: int, arrives: int) -> None:
        with atomic_change(self):
            leg.reschedule(departs, arrives)


class Leg(Entity, part_of=Shipment):
    departs: int = 1
    arrives: int = 2
    closed: bool = False

    def reschedule(self, departs: int, arrives: int) -> None:
        self.departs = departs
        self.arrives = arrives

    @invariant.post
    def days_are_in_order(self):
        if self.departs > self.arrives:
            raise ValidationError({"arrives": ["is before the departure"]})

    @invariant.pre
    def closed_leg_does_not_change(self):
        if self.closed:
            raise ValidationError({"_entity": ["Leg is closed"]})


@pytest.fixture
def shipments(test_domain):
    test_domain.register(Shipment)
    test_domain.register(Leg)
    test_domain.init(traverse=False)


@pytest.mark.usefixtures("shipments")
def test_the_aggregate_opens_atomic_change_for_an_entity():
    leg = Leg()
    shipment = Shipment(legs=[leg])

    with pytest.raises(ValidationError) as exc:
        leg.reschedule(5, 6)
    assert exc.value.messages == {"arrives": ["is before the departure"]}

    shipment.reschedule(leg, 5, 6)
    assert (leg.departs, leg.arrives) == (5, 6)


@pytest.mark.usefixtures("shipments")
def test_atomic_change_refuses_an_entity():
    leg = Leg()
    Shipment(legs=[leg])

    with pytest.raises(AttributeError), atomic_change(leg):
        pass


@pytest.mark.usefixtures("shipments")
def test_a_pre_invariant_on_an_entity_refuses_every_change_in_the_aggregate():
    closed, open_leg = Leg(closed=True), Leg()
    shipment = Shipment(legs=[closed, open_leg])

    with pytest.raises(ValidationError) as exc:
        shipment.carrier = "DHL"
    assert exc.value.messages == {"_entity": ["Leg is closed"]}

    with pytest.raises(ValidationError) as exc:
        open_leg.arrives = 9
    assert exc.value.messages == {"_entity": ["Leg is closed"]}


# --- Value objects and lists


class Card(ValueObject):
    token: str = field(max_length=50)

    @invariant.pre
    def never_runs(self):
        raise ValidationError({"token": ["pre invariant ran"]})


class Wallet(Aggregate):
    card: Card | None = None


@pytest.fixture
def wallets(test_domain):
    test_domain.register(Card)
    test_domain.register(Wallet)
    test_domain.init(traverse=False)


@pytest.mark.usefixtures("wallets")
def test_a_pre_invariant_on_a_value_object_never_runs():
    wallet = Wallet()

    wallet.card = Card(token="first")

    assert wallet.card.token == "first"


@pytest.mark.usefixtures("wallets")
def test_a_second_value_object_replaces_the_first():
    wallet = Wallet(card=Card(token="first"))
    wallet.card = Card(token="second")

    assert wallet.card.token == "second"


class ImportRows(Command, part_of=Ticket):
    rows: list[str]


class ImportAnyRows(Command, part_of=Ticket):
    rows: list[str] = field(min_length=0)


class ImportDefaultRows(Command, part_of=Ticket):
    rows: list[str] = field(default_factory=list)


def test_a_list_field_refuses_an_empty_list_unless_it_is_allowed(test_domain):
    for element in (Ticket, ImportRows, ImportAnyRows, ImportDefaultRows):
        test_domain.register(element)
    test_domain.init(traverse=False)

    with pytest.raises(ValidationError) as exc:
        ImportRows(rows=[])
    assert "rows" in exc.value.messages

    assert ImportAnyRows(rows=[]).rows == []
    assert ImportDefaultRows(rows=[]).rows == []
