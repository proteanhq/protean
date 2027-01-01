"""An integer identity on SQLite gets an integer column and refuses a value too large for it.

The ``uuid`` strategy makes such a value: a 128-bit integer.
"""

import itertools

import pytest
from sqlalchemy import Column, TypeDecorator
from sqlalchemy import String as SAString

from protean import Aggregate, DatabaseModel, Entity, Event, Projection
from protean.domain import Domain
from protean.exceptions import ConfigurationError
from protean.fields import FieldSpec, auto, field
from protean.utils.reflection import id_field
from tests.shared import provider_adapter

SQLITE = {"provider": "sqlite", "database_uri": "sqlite:///:memory:"}
MEMORY = {"provider": "memory"}

_counter = itertools.count(1)


def next_int() -> int:
    return next(_counter)


@pytest.fixture
def sqlite_domain():
    """Build SQLite domains for one test, and close each at teardown."""
    domains = []

    def build(identity_function=None, **config) -> Domain:
        databases = config.pop("databases", {"default": SQLITE})
        domain = Domain(
            name="IntegerIdentity",
            config={"databases": databases, **config},
            identity_function=identity_function,
        )
        domains.append(domain)
        return domain

    yield build

    for domain in domains:
        domain.close()


class Tiny(Aggregate):
    title: str | None = field(max_length=50, default=None)


class Ticket(Aggregate):
    ticket_id: int = auto(identifier=True)
    title: str | None = field(max_length=50, default=None)


# The refusal tests assert the class names ``Ticket``, ``Tiny`` and ``Book``.
# Each namespace class holds one set of these names beside the module-level
# ``Ticket``, ``Tiny`` and ``Book``.
class IdentifierWithNoDefault:
    class Ticket(Aggregate):
        ticket_id = FieldSpec(str, field_kind="identifier", identifier=True)


class InMemory(Aggregate):
    title: str | None = field(max_length=50, default=None)


class OnSqlite(Aggregate, database="sqlite"):
    title: str | None = field(max_length=50, default=None)


class Order(Aggregate):
    order_id: int = field(identifier=True, default_factory=next_int)
    lines: list["Line"] = field(via="order_order_id", default_factory=list)


class Line(Entity, part_of=Order):
    quantity: int | None = None


class Board(Projection):
    board_id: int = auto(identifier=True)
    title: str | None = field(max_length=50, default=None)


class Late(Aggregate):
    title: str | None = field(max_length=50, default=None)


class TicketOfAutoKind(Aggregate):
    ticket_id = FieldSpec(str, field_kind="auto", identifier=True)
    title: str | None = field(max_length=50, default=None)


class TicketWithIntegerFactory(Aggregate):
    ticket_id: int = field(identifier=True, default_factory=next_int)
    title: str | None = field(max_length=50, default=None)


class TicketWithDefault(Aggregate):
    ticket_id = FieldSpec(str, field_kind="identifier", identifier=True, default="1")


class TicketWithDefaultFactory(Aggregate):
    ticket_id: str = field(identifier=True, max_length=255, default_factory=lambda: "7")


class TicketWithStringCode(Aggregate):
    code: str = field(identifier=True, max_length=20)


class TicketWithAnnotatedCode(Aggregate):
    code: int = field(identifier=True)


class TicketWithCustomModel(Aggregate):
    ticket_id: int = auto(identifier=True)


class IntegerAsText(TypeDecorator):
    """Stores an ``int`` of any size as text."""

    impl = SAString(50)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return None if value is None else str(value)

    def process_result_value(self, value, dialect):
        return None if value is None else int(value)


class TicketCustomModel(DatabaseModel, part_of=TicketWithCustomModel):
    ticket_id = Column(IntegerAsText, primary_key=True)


class CustomModelWithoutTheIdentityColumn:
    class Tiny(Aggregate):
        title: str | None = field(max_length=50, default=None)

    class TinyModel(DatabaseModel, part_of=Tiny):
        title = Column(SAString(50))


class Account(Aggregate, event_sourced=True):
    name: str | None = field(max_length=50, default=None)


class Opened(Event, part_of=Account):
    name: str | None = field(max_length=50, default=None)


class RecordWithoutIdentifier(Aggregate, auto_add_id_field=False):
    name: str | None = field(max_length=50, default=None)


class AbstractRecord(Aggregate, abstract=True):
    name: str | None = field(max_length=50, default=None)


class NumberedRecord(AbstractRecord):
    record_id: int = field(identifier=True, default_factory=next_int)


class Named(Entity, abstract=True):
    name: str | None = field(max_length=50, default=None)


class Shelf(Aggregate):
    shelf_id: int = field(identifier=True, default_factory=next_int)
    books: list["Book"] = field(via="shelf_shelf_id", default_factory=list)


class Book(Named, Entity, part_of=Shelf):
    pass


class RegisteredAfterInit:
    class Shelf(Aggregate):
        shelf_id: int = field(identifier=True, default_factory=next_int)

    class Book(Entity, part_of=Shelf):
        name: str | None = field(max_length=50, default=None)


def round_trip(domain, aggregate_cls, **values):
    with domain.domain_context():
        repo = domain.repository_for(aggregate_cls)
        provider = provider_adapter(domain, "default")
        repo._dao
        provider._metadata.create_all(provider._engine)

        saved = aggregate_cls(**values)
        repo.add(saved)
        loaded = repo.get(getattr(saved, id_field(aggregate_cls).field_name))
    return saved, loaded


@pytest.mark.sqlite
class TestIntegerIdentityUnderFunctionStrategy:
    @pytest.fixture
    def domain(self, sqlite_domain):
        return sqlite_domain(
            identity_type="integer",
            identity_strategy="function",
            identity_function=next_int,
        )

    def test_the_model_builds_with_an_integer_id_column(self, domain):
        domain.register(Tiny)

        domain.init(traverse=False)
        with domain.domain_context():
            dao = domain.repository_for(Tiny)._dao
            column = dao.database_model_cls.__table__.columns["id"]
            dialect = provider_adapter(domain, "default")._engine.dialect

        assert column.type.compile(dialect=dialect) == "INTEGER"

    def test_an_aggregate_saves_and_loads_back(self, domain):
        domain.register(Tiny)

        domain.init(traverse=False)
        tiny, loaded = round_trip(domain, Tiny, title="first")

        assert loaded.id == tiny.id
        assert loaded.title == "first"

    def test_a_declared_auto_identifier_saves_and_loads_back(self, domain):
        domain.register(Ticket)

        domain.init(traverse=False)
        ticket, loaded = round_trip(domain, Ticket, title="first")

        assert loaded.ticket_id == ticket.ticket_id
        assert loaded.title == "first"

    def test_a_field_spec_of_kind_auto_gets_an_integer_column(self, domain):
        domain.register(TicketOfAutoKind)

        domain.init(traverse=False)
        ticket, loaded = round_trip(domain, TicketOfAutoKind, title="first")
        with domain.domain_context():
            dao = domain.repository_for(TicketOfAutoKind)._dao
            column = dao.database_model_cls.__table__.columns["ticket_id"]
            dialect = provider_adapter(domain, "default")._engine.dialect

        assert column.type.compile(dialect=dialect) == "INTEGER"
        assert loaded.ticket_id == ticket.ticket_id
        assert type(loaded.ticket_id) is str


def _assert_refused(exc, element_name, provider_name="default", kind="Aggregate"):
    message = str(exc.value)
    assert f"{kind} `{element_name}`" in message
    assert f"provider `{provider_name}` (sqlite)" in message
    assert 'identity_strategy = "function"' in message
    assert "`identity_function`" in message
    assert "field(identifier=True, default_factory=...)" in message
    assert "increment" not in message


@pytest.mark.sqlite
class TestIntegerIdentityUnderUuidStrategyIsRefused:
    def test_the_implicit_id_is_refused(self, sqlite_domain):
        domain = sqlite_domain(identity_type="integer")
        domain.register(Tiny)

        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        _assert_refused(exc, "Tiny")
        assert "no SQL integer column holds it" in str(exc.value)

    def test_an_explicit_auto_identifier_is_refused(self, sqlite_domain):
        domain = sqlite_domain(identity_type="integer")
        domain.register(Ticket)

        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        _assert_refused(exc, "Ticket")

    def test_an_identifier_field_with_no_default_is_refused(self, sqlite_domain):
        domain = sqlite_domain(identity_type="integer")
        domain.register(IdentifierWithNoDefault.Ticket)

        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        _assert_refused(exc, "Ticket")

    def test_only_the_aggregate_on_the_sql_provider_is_refused(self, sqlite_domain):
        domain = sqlite_domain(
            identity_type="integer",
            databases={"default": MEMORY, "sqlite": SQLITE},
        )
        domain.register(InMemory)

        domain.init(traverse=False)  # The memory adapter holds a 128-bit integer.

        domain.register(OnSqlite)

        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        _assert_refused(exc, "OnSqlite", provider_name="sqlite")
        assert "InMemory" not in str(exc.value)

    def test_an_entity_on_the_domain_strategy_is_refused(self, sqlite_domain):
        domain = sqlite_domain(identity_type="integer")
        domain.register(Order)
        domain.register(Line)

        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        _assert_refused(exc, "Line", kind="Entity")

    def test_a_projection_is_refused(self, sqlite_domain):
        domain = sqlite_domain(identity_type="integer")
        domain.register(Board)

        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        _assert_refused(exc, "Board", kind="Projection")

    def test_an_aggregate_registered_after_init_is_refused_on_first_use(
        self, sqlite_domain
    ):
        domain = sqlite_domain(identity_type="integer")
        domain.init(traverse=False)

        domain.register(Late)

        with domain.domain_context():
            with pytest.raises(ConfigurationError) as exc:
                domain.repository_for(Late)._dao

        _assert_refused(exc, "Late")


@pytest.mark.sqlite
class TestIntegerIdentityThatSqliteStores:
    def test_an_integer_identifier_with_a_default_factory(self, sqlite_domain):
        domain = sqlite_domain(identity_type="integer")
        domain.register(TicketWithIntegerFactory)

        domain.init(traverse=False)
        ticket, loaded = round_trip(domain, TicketWithIntegerFactory, title="first")

        assert type(loaded.ticket_id) is int
        assert loaded.ticket_id == ticket.ticket_id
        assert loaded.title == "first"

    def test_an_identifier_with_its_own_default(self, sqlite_domain):
        domain = sqlite_domain(identity_type="integer")
        domain.register(TicketWithDefault)

        domain.init(traverse=False)
        _, loaded = round_trip(domain, TicketWithDefault)

        assert loaded.ticket_id == "1"

    def test_an_identifier_with_its_own_default_factory(self, sqlite_domain):
        domain = sqlite_domain(identity_type="integer")
        domain.register(TicketWithDefaultFactory)

        domain.init(traverse=False)
        _, loaded = round_trip(domain, TicketWithDefaultFactory)

        assert loaded.ticket_id == "7"

    def test_a_numeric_string_identifier_the_caller_fills(self, sqlite_domain):
        domain = sqlite_domain(identity_type="integer")
        domain.register(TicketWithStringCode)

        domain.init(traverse=False)
        _, loaded = round_trip(domain, TicketWithStringCode, code="42")

        assert loaded.code == "42"

    def test_an_integer_identifier_declared_by_its_annotation(self, sqlite_domain):
        domain = sqlite_domain(identity_type="integer")
        domain.register(TicketWithAnnotatedCode)

        domain.init(traverse=False)
        _, loaded = round_trip(domain, TicketWithAnnotatedCode, code=42)

        assert loaded.code == 42

    @pytest.mark.parametrize("identity_type", ["string", "uuid"])
    def test_a_non_integer_domain_identity(self, sqlite_domain, identity_type):
        domain = sqlite_domain(identity_type=identity_type)
        domain.register(Tiny)

        domain.init(traverse=False)
        tiny, loaded = round_trip(domain, Tiny, title="first")

        assert str(loaded.id) == str(tiny.id)


@pytest.mark.sqlite
class TestACustomModelThatDeclaresTheIdentityColumn:
    def test_an_integer_identity_under_the_uuid_strategy_is_stored(self, sqlite_domain):
        domain = sqlite_domain(identity_type="integer")
        domain.register(TicketWithCustomModel)
        domain.register(TicketCustomModel)

        domain.init(traverse=False)
        ticket, loaded = round_trip(domain, TicketWithCustomModel)

        assert loaded.ticket_id == ticket.ticket_id
        assert int(ticket.ticket_id) >= 2**64

    def test_a_custom_model_without_the_identity_column_is_refused(self, sqlite_domain):
        domain = sqlite_domain(identity_type="integer")
        domain.register(CustomModelWithoutTheIdentityColumn.Tiny)
        domain.register(CustomModelWithoutTheIdentityColumn.TinyModel)

        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        _assert_refused(exc, "Tiny")


@pytest.mark.sqlite
class TestElementsWithNoSqlTableAreNotChecked:
    def test_an_event_sourced_aggregate(self, sqlite_domain):
        domain = sqlite_domain(identity_type="integer")
        domain.register(Account)
        domain.register(Opened)

        domain.init(traverse=False)

    def test_an_aggregate_with_no_identifier(self, sqlite_domain):
        domain = sqlite_domain(identity_type="integer")
        domain.register(RecordWithoutIdentifier)

        domain.init(traverse=False)

        assert id_field(RecordWithoutIdentifier) is None

    def test_the_abstract_base_of_a_stored_aggregate(self, sqlite_domain):
        domain = sqlite_domain(identity_type="integer")
        domain.register(NumberedRecord)

        domain.init(traverse=False)
        record, loaded = round_trip(domain, NumberedRecord)

        assert id_field(AbstractRecord) is None
        assert loaded.record_id == record.record_id

    def test_a_concrete_entity_of_an_abstract_entity_is_refused(self, sqlite_domain):
        domain = sqlite_domain(identity_type="integer")
        # `register()` refuses the abstract parent `Named`, so the registry
        # holds only `Shelf` and `Book`.
        domain.register(Shelf)
        domain.register(Book)

        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        _assert_refused(exc, "Book", kind="Entity")

    def test_an_entity_registered_after_init_is_refused(self, sqlite_domain):
        domain = sqlite_domain(identity_type="integer")
        domain.register(RegisteredAfterInit.Shelf)

        domain.init(traverse=False)

        domain.register(RegisteredAfterInit.Book)

        with pytest.raises(ConfigurationError) as exc:
            domain.databases.validate_identity_capacity()

        _assert_refused(exc, "Book", kind="Entity")
