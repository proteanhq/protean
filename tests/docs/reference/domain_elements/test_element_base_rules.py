"""The element bases page: stored names, stream prefixes, failed writes and links."""

import re
from decimal import Decimal

import pytest

from protean import (
    Aggregate,
    DatabaseModel,
    Domain,
    Event,
    EventHandler,
    ValueObject,
    apply,
    atomic_change,
    invariant,
)
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import field
from protean.utils import PART_OF_KINDS
from tests.docs.support import DOCS


class Price(ValueObject):
    amount: Decimal = field(precision=19, scale=4)


class SalePrice(Price):
    pass


def test_value_objects_compare_by_class_and_field_values():
    first, second = Price(amount=Decimal("9.99")), Price(amount=Decimal("9.9900"))

    assert first == second
    assert hash(first) == hash(second)
    assert SalePrice(amount=Decimal("9.99")) != first


def test_an_aggregate_category_always_gets_the_domain_prefix():
    domain = Domain(name="ecommerce")

    class Invoice(Aggregate, stream_category="billing::invoice"):
        number: str

    class InvoiceHandler(EventHandler, stream_category="billing::invoice"):
        pass

    class OrderHandler(EventHandler, stream_category="all_orders"):
        pass

    for element in (Invoice, InvoiceHandler, OrderHandler):
        domain.register(element)
    domain.init(traverse=False)

    assert Invoice.meta_.stream_category == "ecommerce::billing::invoice"
    assert InvoiceHandler.meta_.stream_category == "billing::invoice"
    assert OrderHandler.meta_.stream_category == "ecommerce::all_orders"


def test_a_model_refuses_one_stored_name_for_two_inner_fields(test_domain):
    class Address(ValueObject):
        city: str | None = None
        zip_code: str | None = None

    class Parcel(Aggregate):
        ship: Address | None = None

    class ParcelModel(DatabaseModel, part_of=Parcel, database_type="memory"):
        ship_city = "ship_to"
        ship_zip_code = "ship_to"

    test_domain.register(Parcel)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.register(ParcelModel)
        test_domain.init(traverse=False)

    assert "ship_to" in str(exc.value)


class Seat(Aggregate):
    row: int = 1
    number: int = 1

    @invariant.post
    def number_is_within_the_row(self):
        if self.number > 10:
            raise ValidationError({"number": ["No such seat"]})
        if self.row > 50:
            raise LookupError("No such row")


@pytest.mark.parametrize(
    "change, error",
    [({"row": 2, "number": 11}, ValidationError), ({"row": 51}, LookupError)],
)
def test_a_failed_atomic_change_undoes_the_block(test_domain, change, error):
    test_domain.register(Seat)
    test_domain.init(traverse=False)
    seat = Seat()

    with pytest.raises(error):
        with atomic_change(seat):
            for name, value in change.items():
                setattr(seat, name, value)

    assert (seat.row, seat.number) == (1, 1)


class Deposited(Event, part_of="Account"):
    number: str
    amount: int


class Account(Aggregate, event_sourced=True):
    number: str = field(identifier=True, max_length=20)
    balance: int = 0

    @invariant.post
    def balance_is_within_the_limit(self):
        if self.balance > 100:
            raise ValidationError({"balance": ["Over the limit"]})

    @apply
    def deposited(self, event: Deposited) -> None:
        self.number = event.number
        self.balance += event.amount


def test_a_failed_raise_undoes_the_apply_method_and_keeps_no_event(test_domain):
    test_domain.register(Account)
    test_domain.register(Deposited)
    test_domain.init(traverse=False)

    account = Account(number="A-1")
    account.raise_(Deposited(number="A-1", amount=60))
    with pytest.raises(ValidationError):
        account.raise_(Deposited(number="A-1", amount=60))

    assert account.balance == 60
    assert [event.amount for event in account._events] == [60]


def _listed_part_of_kinds():
    """Return the kinds that the ``part_of`` table of the page lists, by element."""
    page = (DOCS / "reference/domain-elements/element-bases.md").read_text()
    table = page.split("`part_of` accepts these kinds:\n\n")[1].split("\n\n")[0]
    listed = {}
    for row in table.splitlines()[2:]:
        elements, kinds = row.strip("|").split("|")
        for element in re.findall(r"`(\w+)`", elements):
            listed[re.sub(r"(?<!^)(?=[A-Z])", "_", element).upper()] = {
                kind.replace(" ", "_").upper()
                for kind in re.findall(
                    r"\b(?:aggregate|entity|process manager|projection)\b", kinds
                )
            }
    return listed


def test_part_of_takes_the_kinds_the_table_lists():
    assert _listed_part_of_kinds() == {
        element.name: {kind.name for kind in kinds}
        for element, kinds in PART_OF_KINDS.items()
    }
