"""A unique value object field gets a database constraint over its columns.

``TestOnEachDatabase`` and ``TestOnSqlite`` save to a database of their own per
test. The other classes build the table with no server.
"""

import decimal
from contextlib import contextmanager, suppress
from enum import Enum
from unittest import mock

import pytest
import sqlalchemy as sa
from sqlalchemy import orm
from sqlalchemy.dialects import mssql as mssql_dialect
from sqlalchemy.dialects import mysql as mysql_dialect
from sqlalchemy.schema import CreateTable

from protean import (
    Aggregate,
    DatabaseModel,
    Domain,
    Entity,
    Projection,
    Q,
    ValueObject,
)
from protean.adapters.database.sqlalchemy import _compares_length
from protean.exceptions import IncorrectUsageError, TransactionError, ValidationError
from protean.fields import FieldSpec, auto, computed, field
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


class ExplicitContact(Aggregate):
    """Its phone has no default, so the caller passes a phone or ``None``."""

    name: str = field(max_length=50)
    phone: Phone | None = field(unique=True)


class FunctionContact(Aggregate):
    name: str = field(max_length=50)
    phone: Phone | None = field(unique=True, default=None)


class Mailbox(Aggregate):
    name: str = field(max_length=50)
    email: Email | None = field(unique=True, default=None)


class PlainContact(Aggregate):
    """Its unique value is one plain field, for a comparison with a value object."""

    name: str = field(max_length=50)
    phone: str | None = field(max_length=20, unique=True, default=None)


class Branch(Aggregate):
    lines: list["Line"] = field(default_factory=list)


class Line(Entity, part_of=Branch):
    phone: Phone = field(unique=True)


class Listing(Projection):
    listing_id: str = auto(identifier=True)
    phone: Phone = field(unique=True)


class TwoValues(Aggregate):
    name: str = field(max_length=50)
    home: Phone = field(unique=True)
    work: Phone = field(unique=True)


INDIA = Phone(country_code="+91", number="555")
BRITAIN = Phone(country_code="+44", number="555")


def new_domain(element_cls, model_cls=None, provider="memory", uri=None):
    database = {"provider": provider}
    if uri is not None:
        database["database_uri"] = uri
    domain = Domain(name="Contacts", config={"databases": {"default": database}})
    try:
        domain.register(element_cls)
        if element_cls is Line:
            domain.register(Branch)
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

    def test_an_entity(self, database):
        with repository(database, Line) as lines:
            branches = lines._domain.repository_for(Branch)
            branches.add(Branch(lines=[Line(phone=INDIA)]))
            with lost_race(), pytest.raises(TransactionError):
                branches.add(Branch(lines=[Line(phone=INDIA)]))

            assert lines._dao.query.all().total == 1

    def test_a_projection(self, database):
        with repository(database, Listing) as listings:
            listings.add(Listing(phone=INDIA))
            with lost_race(), pytest.raises(TransactionError):
                listings.add(Listing(phone=INDIA))

            assert listings.query.all().total == 1

    @pytest.mark.parametrize("clash", ["home", "work"])
    def test_each_of_two_unique_fields(self, database, clash):
        other = Phone(country_code="+1", number="8")
        with repository(database, TwoValues) as people:
            people.add(TwoValues(name="first", home=INDIA, work=BRITAIN))
            values = {"home": other, "work": other}
            values[clash] = INDIA if clash == "home" else BRITAIN
            with lost_race(), pytest.raises(TransactionError):
                people.add(TwoValues(name="second", **values))

            assert [person.name for person in people.query.all()] == ["first"]

    def test_values_that_differ_in_case_follow_a_plain_unique_field(self, database):
        def outcome(aggregate_cls, lower, upper):
            with repository(database, aggregate_cls) as contacts:
                contacts.add(aggregate_cls(name="first", phone=lower))
                try:
                    contacts.add(aggregate_cls(name="second", phone=upper))
                except TransactionError as error:
                    return type(error)
                return contacts.query.all().total

        # The default collation of SQL Server ignores letter case, and the
        # repository's filter reads "a" and "A" as different.
        expected = TransactionError if database[0] == "mssql" else 2
        assert outcome(PlainContact, "a", "A") == expected
        assert (
            outcome(
                Contact,
                Phone(country_code="+91", number="a"),
                Phone(country_code="+91", number="A"),
            )
            == expected
        )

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

    def test_a_field_with_no_default_stores_none(self, database):
        with repository(database, ExplicitContact) as contacts:
            contacts.add(ExplicitContact(name="first", phone=None))
            with suppress(TransactionError):
                contacts.add(ExplicitContact(name="second", phone=None))
            phones = [contact.phone for contact in contacts.query.all()]

        # SQL Server counts two NULLs as equal in a unique constraint.
        assert phones == ([None] if database[0] == "mssql" else [None, None])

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
            code: str = field(max_length=4)
            number: str = field(max_length=15)

        class Desk(Aggregate):
            line: Line = field(unique=True)

        class DeskModel(DatabaseModel, part_of=Desk, database_type="sqlite"):
            line_code = sa.Column("desk_code")

        assert ["desk_code", "line_number"] in unique_columns(
            table_of(Desk, model_cls=DeskModel)
        )

    @on(ALL_DIALECTS)
    def test_each_unique_field_gets_a_constraint(self, dialect):
        constraints = unique_columns(table_of(TwoValues, dialect))

        assert ["home_country_code", "home_number"] in constraints
        assert ["work_country_code", "work_number"] in constraints

    @on(ALL_DIALECTS)
    def test_a_computed_field_is_left_out(self, dialect):
        """A key column of type ``str`` with no length raises on MySQL and SQL Server."""

        class Seat(ValueObject):
            row: str = field(max_length=2)
            number: int

            @computed
            def label(self) -> str:
                return f"{self.row}{self.number}"

        class Ticket(Aggregate):
            seat: Seat = field(unique=True)

        table = table_of(Ticket, dialect)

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


class WithAWiderConstraint(DatabaseModel, part_of=Contact):
    __table_args__ = (
        sa.UniqueConstraint(
            "phone_country_code", "phone_number", "name", name="phone_and_name"
        ),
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

    def test_a_wider_declared_constraint_does_not_replace_the_generated_one(self):
        constraints = unique_columns(table_of(Contact, "sqlite", WithAWiderConstraint))

        assert ["phone_country_code", "phone_number"] in constraints
        assert ["phone_country_code", "phone_number", "name"] in constraints

    @on(ALL_DIALECTS)
    def test_a_deferred_column_declared_by_a_function(self, dialect):
        class Deferred(DatabaseModel, part_of=Contact):
            phone_number = orm.declared_attr(
                lambda cls: orm.deferred(sa.Column(sa.String(15)))
            )

        table = table_of(Contact, dialect, Deferred)

        assert ["phone_country_code", "phone_number"] in unique_columns(table)


class Wide(ValueObject):
    first: str = field(max_length=500)
    second: str = field(max_length=500)


class WideHolder(Aggregate):
    wide: Wide = field(unique=True)


# Registration refuses an annotated ``str`` with no ``max_length`` in a unique value
# object. A ``FieldSpec`` reaches the check of the database adapter.
class Unbounded(ValueObject):
    code: str = field(max_length=10)
    text = FieldSpec(str, required=True)


class UnboundedHolder(Aggregate):
    held: Unbounded = field(unique=True)


class Digest(ValueObject):
    kind: str = field(max_length=10)
    value: bytes


class DigestHolder(Aggregate):
    held: Digest = field(unique=True)


class Level(Enum):
    HIGH = "high"


class TextValue(ValueObject):
    value = FieldSpec(str, field_kind="text", required=True)


class IdentifierValue(ValueObject):
    value = FieldSpec(str, field_kind="identifier", required=True)


class StringValue(ValueObject):
    value = FieldSpec(str, required=True)


class LevelValue(ValueObject):
    value: Level


def _holder_of(value_cls):
    class Holder(Aggregate):
        held: value_cls | None = field(unique=True, default=None)

    return Holder


UNBOUNDED_HOLDERS = {
    "text": _holder_of(TextValue),
    "identifier": _holder_of(IdentifierValue),
    "string": _holder_of(StringValue),
    "level": _holder_of(LevelValue),
}


class TextModel(DatabaseModel, part_of=Contact):
    phone_number = sa.Column(sa.Text)


class UnlengthedModel(DatabaseModel, part_of=Contact):
    phone_number = sa.Column(sa.String)


class JsonModel(DatabaseModel, part_of=Contact):
    phone_number = sa.Column(sa.JSON)


class NarrowModel(DatabaseModel, part_of=WideHolder):
    wide_first = sa.Column(sa.String(100))


class ExactModel(DatabaseModel, part_of=WideHolder):
    wide_first = sa.Column(sa.String(268))


class Latin1Model(DatabaseModel, part_of=WideHolder):
    wide_first = sa.Column(mysql_dialect.VARCHAR(1000, charset="latin1"))
    wide_second = sa.Column(mysql_dialect.VARCHAR(1000, collation="latin1_bin"))


class Utf8mb3Model(DatabaseModel, part_of=WideHolder):
    wide_first = sa.Column(mysql_dialect.VARCHAR(600, charset="utf8mb3"))
    wide_second = sa.Column(mysql_dialect.VARCHAR(600, charset="utf8mb3"))


class VariantModel(DatabaseModel, part_of=Contact):
    phone_number = sa.Column(
        sa.Text().with_variant(mysql_dialect.VARCHAR(20), "mysql", "mariadb")
    )


class TextVariantModel(DatabaseModel, part_of=Contact):
    phone_number = sa.Column(
        sa.String(20).with_variant(mysql_dialect.TEXT(), "mysql", "mariadb")
    )


class Decorated(sa.TypeDecorator):
    cache_ok = True
    impl = sa.String(800)


class DecoratedText(sa.TypeDecorator):
    cache_ok = True
    impl = sa.Text


class DecoratedModel(DatabaseModel, part_of=WideHolder):
    wide_first = sa.Column(Decorated)


class DecoratedTextModel(DatabaseModel, part_of=Contact):
    phone_number = sa.Column(DecoratedText)


class BinaryModel(DatabaseModel, part_of=WideHolder):
    wide_first = sa.Column(sa.VARBINARY(3000))
    wide_second = sa.Column(sa.VARBINARY(73))


class ExactBinaryModel(DatabaseModel, part_of=WideHolder):
    wide_first = sa.Column(sa.VARBINARY(3000))
    wide_second = sa.Column(sa.VARBINARY(72))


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
            "value object's fields, or the columns that a custom database model "
            "declares."
        )

    @on(["mysql", "mariadb"])
    def test_a_second_build_raises_the_same_error(self, dialect):
        domain = new_domain(WideHolder)
        try:
            provider = provider_for(dialect, domain)
            with domain.domain_context():
                for _ in range(2):
                    with pytest.raises(IncorrectUsageError, match="4000 bytes"):
                        provider.model_for(WideHolder)
        finally:
            domain.close()

    @on(["mysql", "mariadb"])
    @pytest.mark.parametrize(
        ("model_cls", "width"),
        [(Utf8mb3Model, 3600), (DecoratedModel, 5200), (BinaryModel, 3073)],
    )
    def test_the_stored_type_sets_the_width(self, dialect, model_cls, width):
        assert f"need {width} bytes together" in refusal(WideHolder, dialect, model_cls)

    @on(["mysql", "mariadb"])
    @pytest.mark.parametrize(
        "model_cls", [NarrowModel, ExactModel, Latin1Model, ExactBinaryModel]
    )
    def test_a_custom_model_that_fits_the_key(self, dialect, model_cls):
        """Each ``Exact`` model needs 3072 bytes, the whole of the limit."""
        table = table_of(WideHolder, dialect, model_cls)

        assert ["wide_first", "wide_second"] in unique_columns(table)

    @on(["sqlite", "postgresql", "mssql"])
    def test_a_wide_key_is_left_to_the_other_databases(self, dialect):
        assert ["wide_first", "wide_second"] in unique_columns(
            table_of(WideHolder, dialect)
        )

    @on(["mysql", "mariadb"])
    @pytest.mark.parametrize(
        ("aggregate_cls", "message"),
        [
            (
                UnboundedHolder,
                (
                    "Field 'held_text' on 'UnboundedHolder' is a primary key or unique "
                    "column with no max_length. MySQL cannot index a TEXT column "
                    "without a prefix length, so declare one (e.g. max_length=255)."
                ),
            ),
            (
                DigestHolder,
                (
                    "Field 'held_value' on 'DigestHolder' is a primary key or unique "
                    "column stored as a BLOB. InnoDB cannot index a BLOB without a "
                    "prefix length, so it cannot carry a key. Drop the constraint, or "
                    "declare a VARBINARY(n) column for the field in a custom database "
                    "model."
                ),
            ),
        ],
        ids=["string", "bytes"],
    )
    def test_a_column_with_no_bounded_length_on_mysql(
        self, dialect, aggregate_cls, message
    ):
        assert refusal(aggregate_cls, dialect) == message

    @pytest.mark.parametrize(
        ("aggregate_cls", "message"),
        [
            (
                UnboundedHolder,
                (
                    "Field 'held_text' on 'UnboundedHolder' is mapped to a VARCHAR "
                    "column and marked as unique. MSSQL requires an explicit max_length "
                    "for indexed/unique string columns (e.g. max_length=255)."
                ),
            ),
            (
                DigestHolder,
                (
                    "Field 'held_value' on 'DigestHolder' is mapped to a VARBINARY(max) "
                    "column and marked as unique. SQL Server cannot use a "
                    "VARBINARY(max) column as a key. Drop the constraint, or declare a "
                    "VARBINARY(n) column for the field in a custom database model."
                ),
            ),
        ],
        ids=["string", "bytes"],
    )
    def test_a_column_with_no_bounded_length_on_sql_server(
        self, aggregate_cls, message
    ):
        assert refusal(aggregate_cls, "mssql") == message

    @on(["mysql", "mariadb", "mssql"])
    @pytest.mark.parametrize("field_name", ["text", "identifier", "string", "level"])
    def test_each_field_with_no_bounded_length(self, dialect, field_name):
        message = refusal(UNBOUNDED_HOLDERS[field_name], dialect)

        assert message.startswith("Field 'held_value' on 'Holder' is ")
        assert "max_length" in message

    @on(["mysql", "mariadb", "mssql"])
    def test_a_custom_model_gives_a_bytes_column_a_bound(self, dialect):
        table = table_of(DigestHolder, dialect, SizedDigestModel)

        assert any("held_value" in columns for columns in unique_columns(table))

    @on(["sqlite", "postgresql"])
    @pytest.mark.parametrize("aggregate_cls", [UnboundedHolder, DigestHolder])
    def test_the_databases_that_index_it(self, dialect, aggregate_cls):
        assert max(map(len, unique_columns(table_of(aggregate_cls, dialect)))) == 2

    @on(["mysql", "mariadb"])
    @pytest.mark.parametrize(
        "model_cls", [TextModel, UnlengthedModel, JsonModel, DecoratedTextModel]
    )
    def test_a_custom_column_type_on_mysql(self, dialect, model_cls):
        assert refusal(Contact, dialect, model_cls) == (
            "The value object field 'phone' on 'Contact' is unique over the columns "
            "phone_country_code, phone_number. The database cannot index "
            "phone_number in full. Declare a bounded type, such as VARCHAR(n), for "
            "each one in the custom database model."
        )

    @on(["mysql", "mariadb"])
    def test_the_variant_of_a_type_decides(self, dialect):
        table = table_of(Contact, dialect, VariantModel)

        assert ["phone_country_code", "phone_number"] in unique_columns(table)
        assert "cannot index phone_number in full" in refusal(
            Contact, dialect, TextVariantModel
        )

    def test_a_custom_column_type_on_sql_server(self):
        assert "cannot index phone_number in full" in refusal(
            Contact, "mssql", TextModel
        )


class DeclaredDigestModel(DatabaseModel, part_of=DigestHolder):
    held_value = orm.declared_attr(lambda cls: sa.Column(sa.VARBINARY(64)))


@pytest.mark.parametrize("model_cls", [SizedDigestModel, DeclaredDigestModel])
def test_sql_server_does_not_compare_lengths_in_a_unique_value(model_cls):
    """A filter on a constraint column compares no lengths, and one on a plain column does."""
    domain = new_domain(DigestHolder, model_cls)
    try:
        provider = provider_for("mssql", domain)
        with domain.domain_context():
            model = provider.model_for(DigestHolder, model_cls)
    finally:
        domain.close()
    plain = sa.Column("plain", sa.VARBINARY(64))

    assert _compares_length(plain, mssql_dialect.dialect()) is True
    assert _compares_length(model.held_value, mssql_dialect.dialect()) is False
    assert "UNIQUE (held_kind, held_value)" in str(
        CreateTable(model.__table__).compile(dialect=mssql_dialect.dialect())
    )


@pytest.mark.mssql
@pytest.mark.parametrize("model_cls", [SizedDigestModel, DeclaredDigestModel])
def test_the_repository_reports_a_value_that_differs_in_trailing_zeros(model_cls):
    with fresh_database(MSSQL_URI) as uri:
        with repository(("mssql", uri), DigestHolder, model_cls) as holders:
            holders.add(DigestHolder(held=Digest(kind="k", value=b"a")))
            with pytest.raises(ValidationError) as exc:
                holders.add(DigestHolder(held=Digest(kind="k", value=b"a\0")))

    assert list(exc.value.messages) == ["held"]
