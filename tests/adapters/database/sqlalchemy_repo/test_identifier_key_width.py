from datetime import datetime

import pytest

from protean import Aggregate, Entity
from protean.adapters.database.sqlalchemy import (
    _IDENTITY_STRING_LENGTH,
    _MYSQL_BYTES_PER_CHAR,
    _identifier_string_length,
    _link_target_id_field,
    _mysql_field_key_width,
)
from protean.domain import Domain
from protean.fields import FieldSpec, field
from protean.fields.association import _Reference
from protean.utils.reflection import attributes, fields

pytestmark = pytest.mark.no_test_domain

STRING_KEY_WIDTH = _IDENTITY_STRING_LENGTH * _MYSQL_BYTES_PER_CHAR


class Book(Aggregate):
    isbn: str = field(identifier=True, max_length=255)
    pages: list["Page"] = field(via="book_isbn", default_factory=list)


class Page(Entity, part_of=Book):
    number: int | None = None


class Invoice(Aggregate):
    number: int = field(identifier=True)
    lines: list["Line"] = field(via="invoice_number", default_factory=list)


class Line(Entity, part_of=Invoice):
    amount: int | None = None


class Ticket(Aggregate):
    ticket_id: int = field(identifier=True)
    notes: list["Note"] = field(via="ticket_ticket_id", default_factory=list)


class Note(Entity, part_of=Ticket):
    body: str | None = None


class Reading(Aggregate):
    taken_at = FieldSpec(datetime, identifier=True)


@pytest.fixture(params=["string", "integer", "uuid"])
def domain(request):
    domain = Domain(name="KeyWidths", config={"identity_type": request.param})
    try:
        for element in (Book, Page, Invoice, Line, Ticket, Note, Reading):
            domain.register(element)

        domain.init(traverse=False)
        with domain.domain_context():
            yield domain
    finally:
        domain.close()


def _key_width(field_obj) -> int:
    unbounded: list[str] = []
    json_columns: list[str] = []
    width = _mysql_field_key_width("key", field_obj, unbounded, json_columns)
    assert unbounded == [] and json_columns == []
    return width


def _element(domain: Domain, name: str):
    for elements in (domain.registry.aggregates, domain.registry.entities):
        for fqn, record in elements.items():
            if fqn.endswith(f".{name}"):
                return record.cls
    raise LookupError(name)


def test_an_integer_identifier_takes_four_bytes(domain):
    assert _key_width(fields(_element(domain, "Invoice"))["number"]) == 4


def test_a_string_identifier_takes_a_varchar_255_key(domain):
    assert _key_width(fields(_element(domain, "Book"))["isbn"]) == STRING_KEY_WIDTH


def test_a_link_to_an_integer_identifier_takes_four_bytes(domain):
    line = attributes(_element(domain, "Line"))["invoice_number"]

    assert _key_width(line) == 4


def test_a_link_to_a_string_identifier_takes_a_varchar_255_key(domain):
    page = attributes(_element(domain, "Page"))["book_isbn"]

    assert _key_width(page) == STRING_KEY_WIDTH


def test_a_link_to_a_field_declared_integer_identifier_takes_four_bytes(domain):
    note = attributes(_element(domain, "Note"))["ticket_ticket_id"]

    assert _key_width(note) == 4


def test_a_datetime_identifier_takes_a_datetime_6_key(domain):
    # DATETIME(6) is five bytes plus three for the six fractional digits.
    assert _key_width(fields(_element(domain, "Reading"))["taken_at"]) == 8


class Loan(Entity):
    borrower = _Reference("Borrower")


def test_a_link_to_an_unresolved_class_takes_the_domain_identity_width(domain):
    link = attributes(Loan)["borrower_id"]
    assert isinstance(link.reference.to_cls, str)

    expected = {
        "string": STRING_KEY_WIDTH,
        "integer": 4,
        "uuid": 32 * _MYSQL_BYTES_PER_CHAR,
    }
    assert _key_width(link) == expected[domain.config["identity_type"]]


def test_a_link_to_an_unresolved_class_takes_a_255_character_column():
    link = attributes(Loan)["borrower_id"]
    assert isinstance(link.reference.to_cls, str)

    assert _identifier_string_length(_link_target_id_field(link)) == 255


class Product(Aggregate):
    sku: str = field(identifier=True, max_length=13)
    variants: list["Variant"] = field(via="product_sku", default_factory=list)


class Variant(Entity, part_of=Product):
    colour: str | None = field(max_length=20, default=None)


class Customer(Aggregate):
    name: str | None = field(max_length=50, default=None)


@pytest.fixture
def string_domain():
    domain = Domain(name="SizedKeys", config={"identity_type": "string"})
    try:
        for element in (Product, Variant, Customer):
            domain.register(element)

        domain.init(traverse=False)
        with domain.domain_context():
            yield domain
    finally:
        domain.close()


def test_a_str_identifier_takes_four_bytes_per_character(string_domain):
    sku = fields(_element(string_domain, "Product"))["sku"]

    assert _key_width(sku) == 52


def test_a_link_to_a_str_identifier_takes_its_width(string_domain):
    link = attributes(_element(string_domain, "Variant"))["product_sku"]

    assert _key_width(link) == 52


def test_the_added_id_takes_a_varchar_36_key(string_domain):
    added_id = fields(_element(string_domain, "Customer"))["id"]

    assert _key_width(added_id) == 144
