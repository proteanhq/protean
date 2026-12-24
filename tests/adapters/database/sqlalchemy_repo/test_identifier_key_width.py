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
from protean.fields import DateTime, HasMany, Integer, Reference, String, field
from protean.utils.reflection import attributes, fields

pytestmark = pytest.mark.no_test_domain

STRING_KEY_WIDTH = _IDENTITY_STRING_LENGTH * _MYSQL_BYTES_PER_CHAR


class Book(Aggregate):
    isbn: String(identifier=True)
    pages: HasMany("Page")


class Page(Entity, part_of=Book):
    number: Integer()


class Invoice(Aggregate):
    number: Integer(identifier=True)
    lines: HasMany("Line")


class Line(Entity, part_of=Invoice):
    amount: Integer()


class Ticket(Aggregate):
    ticket_id: int = field(identifier=True)
    notes: HasMany("Note")


class Note(Entity, part_of=Ticket):
    body: String()


class Reading(Aggregate):
    taken_at: DateTime(identifier=True)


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
    borrower = Reference("Borrower")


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
    variants: HasMany("Variant")


class Variant(Entity, part_of=Product):
    colour: String(max_length=20)


class Customer(Aggregate):
    name: String(max_length=50)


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

    assert _key_width(sku) == 13 * _MYSQL_BYTES_PER_CHAR


def test_a_link_to_a_str_identifier_takes_its_width(string_domain):
    link = attributes(_element(string_domain, "Variant"))["product_sku"]

    assert _key_width(link) == 13 * _MYSQL_BYTES_PER_CHAR


def test_the_added_id_takes_a_varchar_36_key(string_domain):
    added_id = fields(_element(string_domain, "Customer"))["id"]

    assert _key_width(added_id) == 36 * _MYSQL_BYTES_PER_CHAR
