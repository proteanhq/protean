"""A unique value object field gets a database constraint over its columns.

``TestOnEachDatabase`` saves against a database of its own per test. The other
classes build the table with no server.
"""

import decimal
from contextlib import contextmanager, suppress
from unittest import mock

import pytest
import sqlalchemy as sa
from sqlalchemy import orm
from sqlalchemy.dialects import mssql as mssql_dialect
from sqlalchemy.schema import CreateTable

from protean import Aggregate, DatabaseModel, Domain, Q, ValueObject
from protean.adapters.database.sqlalchemy import _compares_length
from protean.exceptions import IncorrectUsageError, TransactionError, ValidationError
from protean.fields import String, computed, field
from protean.fields import ValueObject as ValueObjectField
from protean.infra import dao_write
from tests.adapters.database.sqlalchemy_repo.test_choices_column_mapping import (
    on,
    provider_for,
)
from tests.shared import MSSQL_URI, MYSQL_URI, POSTGRES_URI, provider_adapter
from tests.support.migrations import fresh_database

pytestmark = pytest.mark.no_test_domain

ALL_DIALECTS = ["sqlite", "postgresql", "mysql", "mariadb", "mssql"]


class Phone(ValueObject):
    country_code: str = field(max_length=4)
    number: str = field(max_length=15)


class Email(ValueObject):
    address: str = field(max_length=100)


class Contact(Aggregate):
    name: str = field(max_length=50)
    phone: Phone | None = field(unique=True, default=None)


class FunctionContact(Aggregate):
    name: str = field(max_length=50)
    phone = ValueObjectField(Phone, unique=True)


class Mailbox(Aggregate):
    name: str = field(max_length=50)
    email: Email | None = field(unique=True, default=None)


class PlainContact(Aggregate):
    """Its unique value is one plain field, for a comparison with a value object."""

    name: str = field(max_length=50)
    phone: str | None = field(max_length=20, unique=True, default=None)


INDIA = Phone(country_code="+91", number="555")
BRITAIN = Phone(country_code="+44", number="555")


def new_domain(aggregate_cls, model_cls=None, provider="memory", uri=None):
    database = {"provider": provider}
    if uri is not None:
        database["database_uri"] = uri
    domain = Domain(name="Contacts", config={"databases": {"default": database}})
    try:
        domain.register(aggregate_cls)
        if model_cls is not None:
            domain.register(model_cls)
        domain.init(traverse=False)
    except Exception:
        domain.close()
        raise
    return domain


def table_of(aggregate_cls, dialect="sqlite", model_cls=None):
    """Return the table that ``dialect`` gets for ``aggregate_cls``, with no server."""
    domain = new_domain(aggregate_cls, model_cls)
    try:
        provider = provider_for(dialect, domain)
        with domain.domain_context():
            arguments = (
                [aggregate_cls] if model_cls is None else [aggregate_cls, model_cls]
            )
            return provider.model_for(*arguments).__table__
    finally:
        domain.close()


def unique_columns(table):
    """Return the column names of every unique constraint on ``table``."""
    return sorted(
        [column.name for column in constraint.columns]
        for constraint in table.constraints
        if isinstance(constraint, sa.UniqueConstraint)
    )


def refusal(aggregate_cls, dialect, model_cls=None) -> str:
    with pytest.raises(IncorrectUsageError) as exc:
        table_of(aggregate_cls, dialect, model_cls)
    return str(exc.value)


@pytest.fixture(
    params=[
        pytest.param("sqlite", marks=pytest.mark.sqlite, id="file"),
        pytest.param("postgresql", marks=pytest.mark.postgresql, id="pg"),
        pytest.param("mysql", marks=pytest.mark.mysql, id="my"),
        pytest.param("mssql", marks=pytest.mark.mssql, id="ms"),
    ]
)
def database(request, tmp_path):
    """Yield the provider name and the URI of an empty database."""
    if request.param == "sqlite":
        yield "sqlite", f"sqlite:///{tmp_path / 'contacts.db'}"
        return
    server = {"postgresql": POSTGRES_URI, "mysql": MYSQL_URI, "mssql": MSSQL_URI}
    with fresh_database(server[request.param]) as uri:
        yield request.param, uri


@contextmanager
def repository(database, aggregate_cls, model_cls=None):
    provider, uri = database
    domain = new_domain(aggregate_cls, model_cls, provider, uri)
    try:
        with domain.domain_context():
            domain.setup_database()
            yield domain.repository_for(aggregate_cls)
    finally:
        domain.close()


def lost_race():
    """Make the repository's check pass, as it does when both saves run at once."""
    return mock.patch.object(dao_write, "_value_object_is_stored", return_value=False)


class TestOnEachDatabase:
    @pytest.mark.parametrize(
        ("aggregate_cls", "attribute", "value"),
        [
            (Contact, "phone", INDIA),
            (FunctionContact, "phone", INDIA),
            (Mailbox, "email", Email(address="a@b.co")),
        ],
    )
    def test_the_database_refuses_a_duplicate_the_check_missed(
        self, database, aggregate_cls, attribute, value
    ):
        with repository(database, aggregate_cls) as contacts:
            contacts.add(aggregate_cls(name="first", **{attribute: value}))
            with lost_race(), pytest.raises(TransactionError):
                contacts.add(aggregate_cls(name="second", **{attribute: value}))

            assert [c.name for c in contacts.query.all()] == ["first"]

    def test_the_database_refuses_an_update_to_a_stored_value(self, database):
        with repository(database, Contact) as contacts:
            contacts.add(Contact(name="first", phone=INDIA))
            contacts.add(Contact(name="second", phone=BRITAIN))
            second = contacts.query.filter(name="second").all().first
            second.phone = INDIA
            with lost_race(), pytest.raises(TransactionError):
                contacts.add(second)

            assert contacts.query.filter(name="second").all().first.phone == BRITAIN

    def test_the_repository_reports_a_stored_duplicate(self, database):
        with repository(database, Contact) as contacts:
            contacts.add(Contact(name="first", phone=INDIA))
            with pytest.raises(ValidationError) as exc:
                contacts.add(Contact(name="second", phone=INDIA))

            assert list(exc.value.messages) == ["phone"]

    def test_values_that_differ_in_one_column_are_saved(self, database):
        with repository(database, Contact) as contacts:
            contacts.add(Contact(name="first", phone=INDIA))
            contacts.add(Contact(name="second", phone=BRITAIN))
            contacts.add(
                Contact(name="third", phone=Phone(country_code="+91", number="6"))
            )

            assert contacts.query.all().total == 3

    def test_records_without_a_value_follow_a_plain_unique_field(self, database):
        def saved(aggregate_cls):
            with repository(database, aggregate_cls) as contacts:
                contacts.add(aggregate_cls(name="first"))
                with suppress(TransactionError):
                    contacts.add(aggregate_cls(name="second"))
                return contacts.query.all().total

        # SQL Server counts two NULLs as equal in a unique constraint.
        expected = 1 if database[0] == "mssql" else 2
        assert saved(PlainContact) == expected
        assert saved(Contact) == expected

    def test_a_changed_value_frees_the_old_one(self, database):
        with repository(database, Contact) as contacts:
            contacts.add(Contact(name="first", phone=INDIA))
            first = contacts.query.all().first
            first.phone = BRITAIN
            contacts.add(first)
            contacts.add(Contact(name="second", phone=INDIA))

            assert contacts.query.all().total == 2

    def test_a_bulk_update_frees_the_old_value(self, database):
        with repository(database, Contact) as contacts:
            contacts.add(Contact(name="first", phone=INDIA))
            updated = contacts._dao.update_all(
                Q(name="first"), {"phone__country_code": "+44", "phone__number": "7"}
            )
            contacts.add(Contact(name="second", phone=INDIA))

            assert updated == 1
            assert contacts.query.all().total == 2

    def test_the_table_holds_one_constraint_and_no_added_column(self, database):
        with repository(database, Contact) as contacts:
            engine = provider_adapter(contacts._domain, "default")._engine
            inspector = sa.inspect(engine)
            columns = {column["name"] for column in inspector.get_columns("contact")}
            unique = [
                index["column_names"]
                for index in inspector.get_indexes("contact")
                if index["unique"]
            ]
            if database[0] == "sqlite":
                unique = [
                    constraint["column_names"]
                    for constraint in inspector.get_unique_constraints("contact")
                ]

        assert columns == {
            "id",
            "name",
            "phone_country_code",
            "phone_number",
            "_version",
        }
        assert ["phone_country_code", "phone_number"] in unique
        assert [names for names in unique if names != ["id"]] == [
            ["phone_country_code", "phone_number"]
        ]


@pytest.mark.sqlite
class TestOnSqlite:
    @pytest.fixture
    def database(self, tmp_path):
        return "sqlite", f"sqlite:///{tmp_path / 'contacts.db'}"

    def test_decimals_of_different_scale_are_equal(self, database):
        class Reading(ValueObject):
            amount: decimal.Decimal
            unit: str = field(max_length=5)

        class Meter(Aggregate):
            reading: Reading = field(unique=True)

        with repository(database, Meter) as meters:
            meters.add(Meter(reading=Reading(amount=decimal.Decimal("1.0"), unit="m")))
            with lost_race(), pytest.raises(TransactionError):
                meters.add(
                    Meter(reading=Reading(amount=decimal.Decimal("1.00"), unit="m"))
                )

            assert meters.query.all().total == 1

    def test_an_atomic_insert_reports_a_duplicate_like_a_plain_unique_field(
        self, database
    ):
        def outcome(aggregate_cls, value):
            with repository(database, aggregate_cls) as contacts:
                contacts.add(aggregate_cls(name="first", phone=value))
                duplicate = aggregate_cls(name="second", phone=value)
                with lost_race(), mock.patch.object(dao_write, "_validate_unique"):
                    try:
                        result = contacts._dao.save_if_absent(duplicate)
                    except Exception as error:
                        result = type(error)
                return result, contacts.query.all().total

        plain = outcome(PlainContact, "555")

        assert plain[1] == 1
        assert outcome(Contact, INDIA) == plain


class TestTheTable:
    @on(ALL_DIALECTS)
    @pytest.mark.parametrize("aggregate_cls", [Contact, FunctionContact])
    def test_several_fields_share_one_constraint(self, dialect, aggregate_cls):
        table = table_of(aggregate_cls, dialect)

        assert ["phone_country_code", "phone_number"] in unique_columns(table)
        assert not table.c.phone_country_code.unique
        assert not table.c.phone_number.unique
        assert set(table.c.keys()) == {
            "id",
            "name",
            "phone_country_code",
            "phone_number",
            "_version",
        }

    @on(ALL_DIALECTS)
    def test_one_field_gets_a_unique_column(self, dialect):
        assert table_of(Mailbox, dialect).c.email_address.unique is True

    def test_a_field_that_is_not_unique_gets_no_constraint(self):
        class Guest(Aggregate):
            phone: Phone | None = None

        assert ["phone_country_code", "phone_number"] not in unique_columns(
            table_of(Guest)
        )

    def test_a_stored_name_of_an_inner_field(self):
        class Line(ValueObject):
            code: String(max_length=4, required=True, referenced_as="line_code")
            number: str = field(max_length=15)

        class Desk(Aggregate):
            line: Line = field(unique=True)

        assert ["line_code", "line_number"] in unique_columns(table_of(Desk))

    def test_a_computed_field_is_left_out(self):
        class Seat(ValueObject):
            row: str = field(max_length=2)
            number: int

            @computed
            def label(self) -> str:
                return f"{self.row}{self.number}"

        class Ticket(Aggregate):
            seat: Seat = field(unique=True)

        table = table_of(Ticket)

        assert "seat_label" in table.c
        assert ["seat_row", "seat_number"] in unique_columns(table)

    def test_only_computed_fields_get_no_constraint(self):
        class Badge(ValueObject):
            @computed
            def label(self) -> str:
                return "badge"

        class Holder(Aggregate):
            badge: Badge = field(unique=True)

        table = table_of(Holder)

        assert "badge_label" in table.c
        assert not table.c.badge_label.unique
        assert ["badge_label"] not in unique_columns(table)


class WithTableArguments(DatabaseModel, part_of=Contact):
    __table_args__ = (
        sa.CheckConstraint("name <> ''", name="named"),
        {"comment": "contacts"},
    )


class WithItsOwnConstraint(DatabaseModel, part_of=Contact):
    __table_args__ = (
        sa.UniqueConstraint("phone_number", "phone_country_code", name="one_phone"),
    )


class TestACustomModel:
    @on(ALL_DIALECTS)
    @pytest.mark.parametrize(
        ("column", "is_unique"),
        [
            (lambda: sa.Column(sa.String(100)), False),
            (lambda: sa.Column(sa.String(100), unique=True), True),
            (lambda: sa.Column("mail"), True),
        ],
        ids=["silent", "unique", "renamed"],
    )
    def test_the_model_decides_for_a_value_of_one_field(
        self, dialect, column, is_unique
    ):
        provider = "mysql" if dialect == "mariadb" else dialect

        class Declared(DatabaseModel, part_of=Mailbox, database_type=provider):
            email_address = column()

        table = table_of(Mailbox, dialect, Declared)

        stored = table.c["mail" if "mail" in table.c else "email_address"]
        assert bool(stored.unique) is is_unique

    @on(ALL_DIALECTS)
    @pytest.mark.parametrize("column", [sa.Column, orm.mapped_column])
    def test_a_renamed_column(self, dialect, column):
        provider = "mysql" if dialect == "mariadb" else dialect

        class Renamed(DatabaseModel, part_of=Contact, database_type=provider):
            phone_number = column("tel")

        table = table_of(Contact, dialect, Renamed)

        assert ["phone_country_code", "tel"] in unique_columns(table)

    def test_table_arguments_are_kept(self):
        table = table_of(Contact, "sqlite", WithTableArguments)

        assert ["phone_country_code", "phone_number"] in unique_columns(table)
        assert "named" in {constraint.name for constraint in table.constraints}
        assert table.comment == "contacts"

    def test_a_declared_constraint_over_the_columns_replaces_the_generated_one(self):
        table = table_of(Contact, "sqlite", WithItsOwnConstraint)

        over_phone = [
            constraint.name
            for constraint in table.constraints
            if isinstance(constraint, sa.UniqueConstraint)
            and "phone_number" in constraint.columns
        ]
        assert over_phone == ["one_phone"]


class Wide(ValueObject):
    first: str = field(max_length=500)
    second: str = field(max_length=500)


class WideHolder(Aggregate):
    wide: Wide = field(unique=True)


class Unbounded(ValueObject):
    code: str = field(max_length=10)
    text: String(max_length=None, required=True)


class UnboundedHolder(Aggregate):
    held: Unbounded = field(unique=True)


class Digest(ValueObject):
    kind: str = field(max_length=10)
    value: bytes


class DigestHolder(Aggregate):
    held: Digest = field(unique=True)


class TextModel(DatabaseModel, part_of=Contact):
    phone_number = sa.Column(sa.Text)


class UnlengthedModel(DatabaseModel, part_of=Contact):
    phone_number = sa.Column(sa.String)


class JsonModel(DatabaseModel, part_of=Contact):
    phone_number = sa.Column(sa.JSON)


class NarrowModel(DatabaseModel, part_of=WideHolder):
    wide_first = sa.Column(sa.String(100))


class SizedDigestModel(DatabaseModel, part_of=DigestHolder):
    held_value = sa.Column(sa.VARBINARY(64))


class TestAKeyTheDatabaseCannotHold:
    @on(["mysql", "mariadb"])
    def test_a_key_over_the_innodb_limit(self, dialect):
        assert refusal(WideHolder, dialect) == (
            "The value object field 'wide' on 'WideHolder' is unique over the "
            "columns wide_first, wide_second, which need 4000 bytes together. "
            "InnoDB caps an index key at 3072 bytes, which is 768 utf8mb4 "
            "characters if the key is all string. Shorten the max_length of the "
            "value object's fields."
        )

    @on(["mysql", "mariadb"])
    def test_a_custom_model_narrows_the_key(self, dialect):
        table = table_of(WideHolder, dialect, NarrowModel)

        assert ["wide_first", "wide_second"] in unique_columns(table)

    @on(["sqlite", "postgresql", "mssql"])
    def test_a_wide_key_is_left_to_the_other_databases(self, dialect):
        assert ["wide_first", "wide_second"] in unique_columns(
            table_of(WideHolder, dialect)
        )

    @on(["mysql", "mariadb", "mssql"])
    @pytest.mark.parametrize(
        ("aggregate_cls", "attribute"),
        [(UnboundedHolder, "text"), (DigestHolder, "value")],
    )
    def test_a_column_with_no_bounded_length(self, dialect, aggregate_cls, attribute):
        message = refusal(aggregate_cls, dialect)

        assert f"'{attribute}'" in message or f"held_{attribute}" in message

    @on(["sqlite", "postgresql"])
    @pytest.mark.parametrize("aggregate_cls", [UnboundedHolder, DigestHolder])
    def test_the_databases_that_index_it(self, dialect, aggregate_cls):
        assert max(map(len, unique_columns(table_of(aggregate_cls, dialect)))) == 2

    @on(["mysql", "mariadb"])
    @pytest.mark.parametrize("model_cls", [TextModel, UnlengthedModel, JsonModel])
    def test_a_custom_column_type_on_mysql(self, dialect, model_cls):
        assert refusal(Contact, dialect, model_cls) == (
            "The value object field 'phone' on 'Contact' is unique over the columns "
            "phone_country_code, phone_number. The database cannot index "
            "phone_number in full. Declare a bounded type, such as VARCHAR(n), for "
            "each one in the custom database model."
        )

    def test_a_custom_column_type_on_sql_server(self):
        assert "cannot index phone_number in full" in refusal(
            Contact, "mssql", TextModel
        )


def test_sql_server_does_not_compare_lengths_in_a_unique_value():
    """A filter on a constraint column compares no lengths, and one on a plain column does."""
    domain = new_domain(DigestHolder, SizedDigestModel)
    try:
        provider = provider_for("mssql", domain)
        with domain.domain_context():
            model = provider.model_for(DigestHolder, SizedDigestModel)
    finally:
        domain.close()
    plain = sa.Column("plain", sa.VARBINARY(64))

    assert _compares_length(plain, mssql_dialect.dialect()) is True
    assert _compares_length(model.held_value, mssql_dialect.dialect()) is False
    assert "UNIQUE (held_kind, held_value)" in str(
        CreateTable(model.__table__).compile(dialect=mssql_dialect.dialect())
    )
