"""A copied event or command converts each converter value to an object of its own."""

from typing import Annotated, Any

import pytest
from pydantic import ConfigDict

from protean import Aggregate, Command, CommandHandler, Event, EventHandler, ValueObject
from protean.core.aggregate import apply
from protean.fields import Identifier, String, field
from protean.fields import ValueObject as ValueObjectField
from protean.testing import given
from protean.utils.mixins import handle


class Money:
    """A mutable class that Protean knows only through its converter."""

    def __init__(self, amount: int) -> None:
        self.amount = amount

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Money) and other.amount == self.amount

    def __hash__(self) -> int:
        return hash(self.amount)


def make_money(value: Any) -> Money:
    return Money(value)


def dump_money(money: Money) -> int:
    return money.amount


type Amount = Annotated[Money, field(converter=make_money, serializer=dump_money)]


def make_money_from_dict(value: Any) -> Money:
    return Money(value["amount"])


def dump_money_to_dict(money: Money) -> dict[str, Any]:
    return {"amount": money.amount}


type AmountDict = Annotated[
    Money, field(converter=make_money_from_dict, serializer=dump_money_to_dict)
]


class Price(ValueObject):
    value: Money = field(converter=make_money, serializer=dump_money)
    source: str | None = field(default=None, init=False)


class Offer(ValueObject):
    title: String()
    price = ValueObjectField(Price)


class Label(ValueObject):
    text: String()


class InvoiceRaised(Event, part_of="Invoice"):
    invoice_id: Identifier(identifier=True)
    total: Money | None = field(
        default=None, converter=make_money, serializer=dump_money
    )
    parts: list[Amount] | None = None
    offer = ValueObjectField(Offer)
    offers: list[Offer] | None = None
    by_name: dict[str, Offer] | None = None
    unique: set[Label] | None = None
    fees: set[AmountDict] | None = None
    label = ValueObjectField(Label)


class DiscountsAgreed(Event, part_of="Invoice"):
    model_config = ConfigDict(strict=True)

    invoice_id: Identifier(identifier=True)
    prices: set[Price] | None = None
    amounts: set[Amount] | None = None


class Invoice(Aggregate, event_sourced=True):
    invoice_id: Identifier(identifier=True)

    @apply
    def raised(self, event: InvoiceRaised) -> None:
        self.invoice_id = event.invoice_id

    @apply
    def agreed(self, event: DiscountsAgreed) -> None:
        self.invoice_id = event.invoice_id


class RaiseInvoice(Command, part_of=Invoice):
    invoice_id: Identifier(identifier=True)
    total: Money | None = field(
        default=None, converter=make_money, serializer=dump_money
    )
    parts: list[Amount] | None = None
    offer = ValueObjectField(Offer)
    offers: list[Offer] | None = None
    by_name: dict[str, Offer] | None = None
    unique: set[Label] | None = None
    fees: set[AmountDict] | None = None
    label = ValueObjectField(Label)


class RaiseInvoiceHandler(CommandHandler, part_of=Invoice):
    @handle(RaiseInvoice)
    def raise_invoice(self, command: RaiseInvoice) -> None: ...


class AgreeDiscounts(Command, part_of=Invoice):
    model_config = ConfigDict(strict=True)

    invoice_id: Identifier(identifier=True)
    prices: set[Price] | None = None
    amounts: set[Amount] | None = None


class InvoiceLedger(EventHandler, part_of=Invoice):
    received: list[InvoiceRaised] = []

    @handle(InvoiceRaised)
    def on_raised(self, event: InvoiceRaised) -> None:
        self.received.append(event)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    InvoiceLedger.received.clear()
    for element in (
        Price,
        Offer,
        Label,
        Invoice,
        InvoiceRaised,
        RaiseInvoice,
        RaiseInvoiceHandler,
        DiscountsAgreed,
        AgreeDiscounts,
        InvoiceLedger,
    ):
        test_domain.register(element)
    test_domain.init(traverse=False)


def raise_copy(test_domain, values):
    invoice = Invoice(invoice_id="i1")
    invoice.raise_(InvoiceRaised(**values))
    return invoice._events[-1]


def enrich_copy(test_domain, values):
    test_domain.register_command_enricher(lambda command: {"tenant": "t1"})
    return test_domain._enrich_command(RaiseInvoice(**values), asynchronous=True)


COPIES = [raise_copy, enrich_copy]


def an_offer(amount: int) -> Offer:
    price = Price.from_dict({"value": amount, "source": "import"}, rebuild=True)
    return Offer(title="a", price=price)


@pytest.mark.parametrize("copy", COPIES)
class TestCopy:
    def test_a_converter_value_is_converted_again(self, test_domain, copy):
        total, part = Money(5), Money(6)

        message = copy(
            test_domain, {"invoice_id": "i1", "total": total, "parts": [part]}
        )
        total.amount = 50
        part.amount = 60

        assert message.total == Money(5)
        assert list(message.parts) == [Money(6)]
        assert message.payload["total"] == 5
        assert message.payload["parts"] == [6]

    def test_a_converter_value_in_a_value_object_is_converted_again(
        self, test_domain, copy
    ):
        single, listed, named = an_offer(1), an_offer(2), an_offer(3)

        message = copy(
            test_domain,
            {
                "invoice_id": "i1",
                "offer": single,
                "offers": [listed],
                "by_name": {"x": named},
            },
        )
        for offer in (single, listed, named):
            offer.price.value.amount = 99

        assert message.offer == an_offer(1)
        assert list(message.offers) == [an_offer(2)]
        assert dict(message.by_name) == {"x": an_offer(3)}
        assert message.offer.price.source == "import"

    def test_a_set_whose_items_serialize_to_dicts_is_converted_again(
        self, test_domain, copy
    ):
        fee = Money(7)

        message = copy(test_domain, {"invoice_id": "i1", "fees": {fee}})
        fee.amount = 70

        assert list(message.fees) == [Money(7)]

    def test_a_value_object_with_no_converter_field_is_kept(self, test_domain, copy):
        label = Label(text="a")
        one = Label(text="b")

        message = copy(
            test_domain, {"invoice_id": "i1", "label": label, "unique": {one}}
        )

        assert message.label is label
        assert [item is one for item in message.unique] == [True]


class TestCopyOfAStrictMessage:
    """A strict message takes a set field only as a set."""

    @pytest.fixture
    def values(self) -> dict[str, Any]:
        return {
            "invoice_id": "i1",
            "prices": {Price(value=1), Price(value=2)},
            "amounts": {Money(3), Money(4)},
        }

    def test_a_raised_event_keeps_its_sets(self, values):
        invoice = Invoice(invoice_id="i1")

        invoice.raise_(DiscountsAgreed(**values))

        [event] = invoice._events
        assert event.prices == values["prices"]
        assert event.amounts == values["amounts"]
        originals = {id(price) for price in values["prices"]}
        assert originals.isdisjoint(id(price) for price in event.prices)

    def test_an_enriched_command_keeps_its_sets(self, test_domain, values):
        test_domain.register_command_enricher(lambda command: {"tenant": "t1"})

        command = test_domain._enrich_command(
            AgreeDiscounts(**values), asynchronous=True
        )

        assert command.prices == values["prices"]
        assert command.amounts == values["amounts"]


def test_given_passes_a_handler_values_of_its_own(test_domain):
    test_domain.config["event_processing"] = "sync"
    total, offer = Money(5), an_offer(1)
    event = InvoiceRaised(invoice_id="i1", total=total, offer=offer)

    given(Invoice, event).process(RaiseInvoice(invoice_id="i1"))
    [received] = InvoiceLedger.received
    received.total.amount = 50
    received.offer.price.value.amount = 10

    assert total == Money(5)
    assert offer == an_offer(1)
    assert event.payload["total"] == 5
