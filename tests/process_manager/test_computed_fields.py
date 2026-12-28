"""A process manager stores a ``@computed`` value in its transition event and computes it on load."""

from datetime import timedelta
from decimal import Decimal

import pytest

from protean import Aggregate, Event, ProcessManager, ValueObject
from protean.exceptions import InvalidOperationError, ValidationError
from protean.fields import computed
from protean.utils.mixins import handle


class Invoice(Aggregate):
    number: str


class InvoiceIssued(Event, part_of=Invoice):
    invoice_id: str
    total: Decimal


class Money(ValueObject):
    amount: Decimal
    held_for: timedelta = timedelta(days=1)

    @computed
    def tax(self) -> Decimal:
        return self.amount * 2


class CollectionPM(ProcessManager, stream_categories=["test::invoice"]):
    invoice_id: str
    outstanding: Decimal
    price: Money | None = None

    @computed
    def reminder_fee(self) -> Decimal:
        return self.outstanding / 10

    @computed
    def due(self) -> Money:
        return Money(amount=self.outstanding + 1)

    @handle(InvoiceIssued, start=True, correlate="invoice_id")
    def on_issued(self, event: InvoiceIssued) -> None:
        self.outstanding = event.total
        self.price = Money(amount=event.total)


@pytest.fixture(autouse=True)
def register(test_domain):
    for element in (Invoice, InvoiceIssued, Money, CollectionPM):
        test_domain.register(element)
    test_domain.init(traverse=False)


def _transitions(test_domain) -> list:
    return test_domain.event_store.read(f"{CollectionPM.meta_.stream_category}-1")


def test_the_transition_holds_the_value_and_a_load_computes_it_again(
    test_domain, monkeypatch
):
    CollectionPM._handle(InvoiceIssued(invoice_id="1", total=Decimal(50)))

    messages = _transitions(test_domain)
    assert [m.to_domain_object().state["reminder_fee"] for m in messages] == ["5"]

    monkeypatch.setattr(
        CollectionPM.reminder_fee, "method", lambda self: self.outstanding / 5
    )
    loaded = CollectionPM._from_transitions(messages, "1")

    assert loaded.outstanding == Decimal(50)
    assert loaded.reminder_fee == Decimal(10)
    assert loaded.to_dict()["reminder_fee"] == "10"


def test_the_transition_holds_the_values_inside_a_value_object(test_domain):
    CollectionPM._handle(InvoiceIssued(invoice_id="1", total=Decimal(50)))

    [message] = messages = _transitions(test_domain)
    state = message.to_domain_object().state
    loaded = CollectionPM._from_transitions(messages, "1")

    assert state["price"] == {"amount": "50", "held_for": "P1D", "tax": "100"}
    assert state["due"] == {"amount": "51", "held_for": "P1D", "tax": "102"}
    assert loaded.price == Money(amount=Decimal(50))
    assert loaded.price.tax == Decimal(100)


def test_a_failing_formula_stores_no_transition(test_domain, monkeypatch):
    monkeypatch.setattr(
        CollectionPM.reminder_fee, "method", lambda self: self.outstanding.missing
    )

    with pytest.raises(AttributeError, match="missing"):
        CollectionPM._handle(InvoiceIssued(invoice_id="1", total=Decimal(50)))

    assert _transitions(test_domain) == []


def test_a_value_from_the_caller_is_refused():
    with pytest.raises(ValidationError) as exc:
        CollectionPM(invoice_id="1", outstanding=Decimal(1), reminder_fee=1)
    assert list(exc.value.messages) == ["reminder_fee"]

    pm = CollectionPM(invoice_id="1", outstanding=Decimal(1))
    with pytest.raises(InvalidOperationError, match="CollectionPM.reminder_fee"):
        pm.reminder_fee = 1
