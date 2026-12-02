"""A declared ``String`` or ``Integer`` identifier saves and loads back on every
provider, whatever the domain's ``identity_type``."""

import pytest

from protean.core.aggregate import BaseAggregate
from protean.fields import Integer, String


class Book(BaseAggregate):
    isbn: String(identifier=True)
    title: String(max_length=50)


class Invoice(BaseAggregate):
    number: Integer(identifier=True)
    customer: String(max_length=50)


@pytest.mark.basic_storage
@pytest.mark.parametrize("identity_type", ["string", "integer", "uuid"])
class TestDeclaredIdentifierRoundTrip:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain, identity_type):
        # The column types are built when the schema is created, after this.
        test_domain.config["identity_type"] = identity_type
        test_domain.register(Book)
        test_domain.register(Invoice)
        test_domain.init(traverse=False)

    def test_a_string_identifier(self, test_domain):
        repo = test_domain.repository_for(Book)
        repo.add(Book(isbn="978-1", title="T"))

        loaded = repo.get("978-1")

        assert loaded.isbn == "978-1"
        assert type(loaded.isbn) is str
        assert loaded.title == "T"

    def test_an_integer_identifier(self, test_domain):
        repo = test_domain.repository_for(Invoice)
        repo.add(Invoice(number=7, customer="Ann"))

        loaded = repo.get(7)

        assert loaded.number == 7
        assert type(loaded.number) is int
        assert loaded.customer == "Ann"
