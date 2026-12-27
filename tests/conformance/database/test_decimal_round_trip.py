"""A ``Decimal`` with more digits than a float holds loads back equal on every database adapter."""

from decimal import Decimal

import pytest

from protean import Aggregate, ValueObject
from protean.fields import ValueObject as ValueObjectField
from protean.fields import field
from protean.port.database import DatabaseCapabilities

pytestmark = pytest.mark.requires(
    DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER
)

LONG = Decimal("123456789012345.1234")
OTHER_LONG = Decimal("123456789012345.1235")


class SizedPrice(ValueObject):
    amount: Decimal | None = field(default=None, precision=19, scale=4)


class SizedInvoice(Aggregate):
    total: Decimal = field(precision=19, scale=4)
    discount: Decimal | None = field(default=None, precision=19, scale=4)
    rate: Decimal | None = field(
        default=None, precision=19, scale=4, choices=[LONG, OTHER_LONG]
    )
    price = ValueObjectField(SizedPrice)


class BarePrice(ValueObject):
    amount: Decimal | None = None


class BareInvoice(Aggregate):
    total: Decimal
    discount: Decimal | None = None
    rate: Decimal | None = field(default=None, choices=[LONG, OTHER_LONG])
    price = ValueObjectField(BarePrice)


@pytest.fixture(
    params=[(SizedInvoice, SizedPrice), (BareInvoice, BarePrice)],
    ids=["sized", "bare"],
)
def elements(request, test_domain):
    """Return the invoice and price classes, registered."""
    invoice_cls, price_cls = request.param
    provider = test_domain.config["databases"]["default"]["provider"]
    if invoice_cls is BareInvoice and provider in ("mysql", "mssql"):
        pytest.skip("The adapter refuses a Decimal without precision and scale")
    test_domain.register(price_cls)
    test_domain.register(invoice_cls)
    test_domain.init(traverse=False)
    return invoice_cls, price_cls


def test_every_digit_of_each_field_loads_back(test_domain, elements, db):
    invoice_cls, price_cls = elements
    repository = test_domain.repository_for(invoice_cls)
    invoice = invoice_cls(
        total=LONG, discount=-LONG, rate=OTHER_LONG, price=price_cls(amount=LONG)
    )
    repository.add(invoice)

    loaded = repository.get(invoice.id)

    assert loaded.total == LONG
    assert loaded.discount == -LONG
    assert loaded.rate == OTHER_LONG
    assert loaded.price.amount == LONG


def test_an_unset_optional_decimal_loads_as_none(test_domain, elements, db):
    invoice_cls, _ = elements
    repository = test_domain.repository_for(invoice_cls)
    invoice = invoice_cls(total=LONG)
    repository.add(invoice)

    loaded = repository.get(invoice.id)

    assert loaded.total == LONG
    assert loaded.discount is None
    assert loaded.rate is None


@pytest.mark.parametrize("lookup", ["total", "rate", "price__amount"])
def test_a_filter_tells_two_long_values_apart(test_domain, elements, db, lookup):
    invoice_cls, price_cls = elements
    repository = test_domain.repository_for(invoice_cls)
    for amount in (LONG, OTHER_LONG):
        repository.add(
            invoice_cls(total=amount, rate=amount, price=price_cls(amount=amount))
        )

    found = repository.query.filter(**{lookup: OTHER_LONG}).all().items

    assert [invoice.total for invoice in found] == [OTHER_LONG]


def test_a_changed_value_loads_back(test_domain, elements, db):
    invoice_cls, _ = elements
    repository = test_domain.repository_for(invoice_cls)
    invoice = invoice_cls(total=LONG)
    repository.add(invoice)

    loaded = repository.get(invoice.id)
    loaded.total = OTHER_LONG
    repository.add(loaded)

    assert repository.get(invoice.id).total == OTHER_LONG
