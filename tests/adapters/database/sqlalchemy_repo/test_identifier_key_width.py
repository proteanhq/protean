import pytest

from protean import Aggregate, Entity
from protean.adapters.database.sqlalchemy import (
    _IDENTITY_STRING_LENGTH,
    _MYSQL_BYTES_PER_CHAR,
    _mysql_field_key_width,
)
from protean.domain import Domain
from protean.fields import Auto, DateTime, HasMany, Integer, Reference, String
from protean.utils.reflection import attributes, fields

pytestmark = pytest.mark.no_test_domain

STRING_KEY_WIDTH = _IDENTITY_STRING_LENGTH * _MYSQL_BYTES_PER_CHAR


@pytest.fixture(params=["string", "integer", "uuid"])
def domain(request):
    domain = Domain(name="KeyWidths", config={"identity_type": request.param})

    class Book(Aggregate):
        isbn: String(identifier=True)
        pages: HasMany("Page")

    domain.register(Book)

    class Page(Entity, part_of=Book):
        number: Integer()

    domain.register(Page)

    class Invoice(Aggregate):
        number: Integer(identifier=True)
        lines: HasMany("Line")

    domain.register(Invoice)

    class Line(Entity, part_of=Invoice):
        amount: Integer()

    domain.register(Line)

    class Ticket(Aggregate):
        ticket_id: Auto(identifier=True, increment=True)
        notes: HasMany("Note")

    domain.register(Ticket)

    class Note(Entity, part_of=Ticket):
        body: String()

    domain.register(Note)

    class Reading(Aggregate):
        taken_at: DateTime(identifier=True)

    domain.register(Reading)

    domain.init(traverse=False)
    with domain.domain_context():
        yield domain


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


def test_a_link_to_an_auto_increment_identifier_takes_four_bytes(domain):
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
