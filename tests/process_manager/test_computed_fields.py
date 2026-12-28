"""A process manager stores a ``@computed`` value in its transition event and computes it on load."""

from decimal import Decimal

import pytest

from protean import Aggregate, Event, ProcessManager
from protean.exceptions import InvalidOperationError, ValidationError
from protean.fields import computed
from protean.utils.mixins import handle


class Invoice(Aggregate):
    number: str


class InvoiceIssued(Event, part_of=Invoice):
    invoice_id: str
    total: Decimal


class CollectionPM(ProcessManager, stream_categories=["test::invoice"]):
    invoice_id: str
    outstanding: Decimal

    @computed
    def reminder_fee(self) -> Decimal:
        return self.outstanding / 10

    @handle(InvoiceIssued, start=True, correlate="invoice_id")
    def on_issued(self, event: InvoiceIssued) -> None:
        self.outstanding = event.total


@pytest.fixture(autouse=True)
def register(test_domain):
    for element in (Invoice, InvoiceIssued, CollectionPM):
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
