import pytest

from protean import Aggregate
from protean.fields import field
from protean.port.database import DatabaseCapabilities


class Book(Aggregate):
    isbn: str = field(identifier=True, max_length=255)
    title: str | None = field(max_length=50, default=None)


class Invoice(Aggregate):
    number: int = field(identifier=True)
    customer: str | None = field(max_length=50, default=None)


@pytest.mark.requires(DatabaseCapabilities.CRUD)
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
