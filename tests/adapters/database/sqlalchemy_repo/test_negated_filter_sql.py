"""The SQL that a comparison renders inside a negation, and outside one."""

import pytest
from sqlalchemy import (
    JSON,
    Column,
    Integer,
    String,
    create_engine,
    insert,
    null,
    orm,
    select,
)
from sqlalchemy.dialects import mssql, mysql, postgresql, sqlite
from sqlalchemy.orm import DeclarativeBase

from protean import Aggregate, Domain, F, ValueObject
from protean.adapters.database.sqlalchemy import (
    SADAO,
    MssqlDatabase,
    MysqlDatabase,
    PostgresqlDatabase,
    SADatabase,
    SqliteDatabase,
)
from protean.fields import field
from protean.port.dao import LookupPort
from protean.utils.query import Q

pytestmark = pytest.mark.no_test_domain

DIALECTS = {
    SqliteDatabase: sqlite.dialect,
    PostgresqlDatabase: postgresql.dialect,
    MysqlDatabase: mysql.dialect,
    MssqlDatabase: mssql.dialect,
}


class Base(DeclarativeBase):
    pass


class Person(Base):
    __tablename__ = "person"

    id = Column(Integer, primary_key=True)
    name = Column(String(50), nullable=False)
    city = Column(String(50), nullable=False)
    country = Column(String(50))
    region = Column(String(50))
    tags = Column(postgresql.ARRAY(String))
    labels = Column(postgresql.ARRAY(String), nullable=False)
    settings = Column(JSON)
    options = Column(JSON(none_as_null=True))


def _sql(criteria, provider=SqliteDatabase, model=Person):
    dao = object.__new__(SADAO)
    dao.provider = object.__new__(provider)
    dao.database_model_cls = Person
    return str(
        dao._build_filters(criteria, model).compile(dialect=DIALECTS[provider]())
    )


@pytest.fixture
def custom_lookup():
    """Return a function that registers a lookup written on ``LookupPort`` alone."""
    registered = []

    def register(name, **attributes):
        class CustomLookup(LookupPort):
            lookup_name = name

            def __init__(self, source, target, *, database_model_cls=None):
                self.source, self.target = source, target
                self.database_model_cls = database_model_cls

            def as_expression(self):
                column = getattr(self.database_model_cls, self.source)
                return column.op("~~", is_comparison=True)(self.target)

        for key, value in attributes.items():
            setattr(CustomLookup, key, value)
        SADatabase.register_lookup(CustomLookup)
        registered.append(CustomLookup)

    yield register

    for lookup in registered:
        SADatabase._delist_lookup(lookup)
    SADatabase._clear_cached_lookups()


@pytest.mark.parametrize("provider", DIALECTS)
@pytest.mark.parametrize(
    "criteria",
    [
        Q(country="US"),
        Q(country__in=["US", "CA"]),
        Q(country__in=["US", None]),
        Q(country__gte="US"),
        Q(country=F("region")),
        Q(country="US") | (Q(region="West") & Q(name="Ann")),
    ],
)
def test_a_filter_outside_a_negation_has_no_check(provider, criteria):
    sql = _sql(criteria, provider)

    assert "person.country" in sql
    assert "IS NOT NULL" not in sql
    assert "coalesce" not in sql


class TestTheCheckInsideANegation:
    def test_a_nullable_column_gets_one_check(self):
        assert _sql(~Q(country="US")) == (
            "NOT (person.country IS NOT NULL AND person.country = ?)"
        )

    @pytest.mark.parametrize("provider", DIALECTS)
    @pytest.mark.parametrize(
        "criteria", [~Q(name="Ann"), ~Q(name__in=["Ann"]), ~Q(name=F("city"))]
    )
    def test_a_column_that_cannot_be_null_gets_none(self, provider, criteria):
        sql = _sql(criteria, provider)

        assert "person.name" in sql
        assert "NULL" not in sql

    def test_every_comparison_at_any_depth_gets_its_check(self):
        criteria = ~(Q(country="US") | (Q(region="West") & Q(name="Ann")))

        assert _sql(criteria) == (
            "NOT (person.country IS NOT NULL AND person.country = ?"
            " OR person.region IS NOT NULL AND person.region = ?"
            " AND person.name = ?)"
        )

    def test_a_comparison_beside_a_negated_node_gets_none(self):
        assert _sql(Q(region="West") & ~Q(country="US")) == (
            "person.region = ? AND "
            "NOT (person.country IS NOT NULL AND person.country = ?)"
        )

    def test_a_double_negation_gets_its_check(self):
        assert _sql(~~Q(country="US")) == (
            "NOT (NOT (person.country IS NOT NULL AND person.country = ?))"
        )

    @pytest.mark.parametrize(
        ("criteria", "expected"),
        [
            (~Q(country__isnull=True), "person.country IS NOT NULL"),
            (~Q(country__isnull=False), "person.country IS NULL"),
            (~Q(country=None), "person.country IS NOT NULL"),
            (~Q(country=null()), "person.country IS NOT NULL"),
        ],
    )
    def test_a_null_test_gets_none(self, criteria, expected):
        assert _sql(criteria) == expected

    def test_the_check_names_the_column_of_an_alias(self):
        other = orm.aliased(Person, name="other")

        assert _sql(~Q(country="US"), model=other) == (
            "NOT (other.country IS NOT NULL AND other.country = ?)"
        )

    def test_the_check_has_no_collation_on_sql_server(self):
        assert _sql(~Q(country="US"), MssqlDatabase).startswith(
            "NOT (person.country IS NOT NULL AND "
        )


class TestAFieldReference:
    @pytest.mark.parametrize(
        ("criteria", "checked"),
        [
            (~Q(country=F("name")), ["country"]),
            (~Q(name=F("country")), ["country"]),
            (~Q(country__lt=F("region")), ["country", "region"]),
        ],
    )
    def test_each_nullable_side_gets_a_check(self, criteria, checked):
        sql = _sql(criteria)

        assert sql.count("IS NOT NULL") == len(checked)
        for name in checked:
            assert f"person.{name} IS NOT NULL" in sql

    def test_the_check_of_the_target_names_the_column_of_an_alias(self):
        other = orm.aliased(Person, name="other")

        assert _sql(~Q(name=F("country")), model=other) == (
            "NOT (other.country IS NOT NULL AND other.name = other.country)"
        )


class TestInWithNone:
    def test_a_filter_keeps_none(self):
        dao = object.__new__(SADAO)
        dao.provider = object.__new__(SqliteDatabase)
        dao.database_model_cls = Person

        def sql(criteria):
            # SQLAlchemy 2.0 writes ``NULL`` into the list and 2.1 binds ``None``.
            # Literal values read the same on both.
            return str(
                dao._build_filters(criteria).compile(
                    compile_kwargs={"literal_binds": True}
                )
            )

        assert "IN ('US', NULL)" in sql(Q(country__in=["US", None]))
        assert "IN ('US')" in sql(~Q(country__in=["US", None]))


class TestAny:
    @staticmethod
    def _sql_without_casts(criteria):
        # SQLAlchemy 2.1 casts the bound item and 2.0 does not.
        return _sql(criteria, PostgresqlDatabase).replace("::VARCHAR", "")

    def test_a_filter_has_no_coalesce(self):
        assert self._sql_without_casts(Q(tags__any="x")) == (
            "%(tags_1)s = ANY (person.tags)"
        )

    def test_a_negation_reads_an_unknown_result_as_false(self):
        assert self._sql_without_casts(~Q(labels__any="x")) == (
            "NOT coalesce(%(labels_1)s = ANY (person.labels), false)"
        )

    def test_a_none_target_has_no_coalesce(self):
        assert "coalesce" not in _sql(~Q(labels__any=None), PostgresqlDatabase)


class TestACustomLookup:
    def test_it_gets_the_check(self, custom_lookup):
        custom_lookup("resembles")

        assert _sql(~Q(country__resembles="US")) == (
            "NOT (person.country IS NOT NULL AND (person.country ~~ ?))"
        )

    def test_a_null_safe_one_gets_none(self, custom_lookup):
        custom_lookup("resembles", null_safe=True)

        assert "IS NOT NULL" not in _sql(~Q(country__resembles="US"))

    @pytest.mark.parametrize("target", ["region", "name"])
    def test_a_null_safe_one_gets_the_check_of_a_nullable_f_target(
        self, custom_lookup, target
    ):
        def as_expression(self):
            model = self.database_model_cls
            return getattr(model, self.source) == getattr(model, self.target.name)

        custom_lookup("resembles", null_safe=True, as_expression=as_expression)
        sql = _sql(~Q(country__resembles=F(target)))

        assert "person.country IS NOT NULL" not in sql
        assert ("person.region IS NOT NULL" in sql) == (target == "region")
        assert "person.name IS NOT NULL" not in sql

    def test_a_null_safe_one_keeps_a_record_with_an_unset_f_target(self, custom_lookup):
        def as_expression(self):
            model = self.database_model_cls
            source = getattr(model, self.source)
            return source.is_distinct_from(getattr(model, self.target.name))

        custom_lookup("differs", null_safe=True, as_expression=as_expression)

        class Traveller(Aggregate):
            name: str
            country: str | None = None
            home: str | None = None

        domain = Domain(name="Travellers")
        domain.config["databases"]["default"] = {
            "provider": "sqlite",
            "database_uri": "sqlite://",
        }
        domain.register(Traveller)
        domain.init(traverse=False)
        with domain.domain_context():
            repo = domain.repository_for(Traveller)
            provider = repo._dao._adapter.provider
            try:
                provider.create_schema()
                for name, country, home in (
                    ("same", "US", "US"),
                    ("other", "US", "CA"),
                    ("left", None, "US"),
                    ("right", "US", None),
                    ("both", None, None),
                ):
                    repo.add(Traveller(name=name, country=country, home=home))
                query = repo.query.exclude(country__differs=F("home"))

                assert {t.name for t in query.all()} == {"same", "right", "both"}
                assert query.delete() == 3
                assert {t.name for t in repo.query.all()} == {"other", "left"}
            finally:
                provider.close()

    @pytest.mark.parametrize(
        ("null_safe", "excluded"), [(True, {"Ann"}), (False, {"Ann", "Cy"})]
    )
    def test_one_that_matches_null_needs_null_safe(
        self, custom_lookup, null_safe, excluded
    ):
        """Without ``null_safe``, the filter and its negation both return Cy."""

        def as_expression(self):
            column = getattr(self.database_model_cls, self.source)
            return column.is_distinct_from(self.target)

        custom_lookup("differs", null_safe=null_safe, as_expression=as_expression)

        class RowBase(DeclarativeBase):
            pass

        class Traveller(RowBase):
            __tablename__ = "traveller"

            name = Column(String(50), primary_key=True)
            country = Column(String(50))

        dao = object.__new__(SADAO)
        dao.provider = object.__new__(SqliteDatabase)
        dao.database_model_cls = Traveller
        criteria = Q(country__differs="US")
        engine = create_engine("sqlite://")
        try:
            with engine.begin() as connection:
                RowBase.metadata.create_all(connection)
                connection.execute(
                    insert(Traveller),
                    [
                        {"name": "Ann", "country": "US"},
                        {"name": "Bob", "country": "CA"},
                        {"name": "Cy", "country": None},
                    ],
                )

                def names(condition):
                    query = select(Traveller.name).where(dao._build_filters(condition))
                    return set(connection.scalars(query))

                assert names(criteria) == {"Bob", "Cy"}
                assert names(~criteria) == excluded
        finally:
            engine.dispose()


class TestJSONNull:
    """A JSON column can hold JSON ``null``, which ``IS NOT NULL`` counts as a value."""

    def test_a_comparison_with_a_value_gets_no_json_check(self):
        assert _sql(~Q(settings={"k": 1})) == (
            "NOT (person.settings IS NOT NULL AND person.settings = ?)"
        )

    def test_an_ordering_lookup_with_a_value_gets_the_json_check(self):
        assert "person.settings !=" in _sql(~Q(settings__gt={"k": 1}))

    def test_a_column_that_stores_sql_null_gets_no_json_check(self):
        sql = _sql(~Q(options__gt={"k": 1}))

        assert "person.options IS NOT NULL" in sql
        assert "person.options !=" not in sql

    def test_a_postgresql_json_column_gets_no_json_check(self):
        class PgBase(DeclarativeBase):
            pass

        class Row(PgBase):
            __tablename__ = "row"

            engine = type("Engine", (), {"dialect": postgresql.dialect()})
            id = Column(Integer, primary_key=True)
            plain = Column(JSON)
            document = Column(postgresql.JSONB)

        plain = _sql(~Q(plain__lt=F("id")), PostgresqlDatabase, Row)
        document = _sql(~Q(document__lt=F("id")), PostgresqlDatabase, Row)

        assert "row.plain IS NOT NULL" in plain
        assert "row.plain !=" not in plain
        assert "row.document !=" in document

    def test_only_a_field_that_can_be_unset_gets_the_json_check(self):
        class Options(ValueObject):
            limits: dict[str, int]

        class Account(Aggregate):
            required: dict[str, int]
            defaulted: dict[str, int] = field(default_factory=dict)
            optional: dict[str, int] | None = None
            required_or_none: list[str] | None
            options: Options | None = None

        domain = Domain(name="Accounts")
        domain.config["databases"]["default"] = {
            "provider": "sqlite",
            "database_uri": "sqlite://",
        }
        domain.register(Options)
        domain.register(Account)
        domain.init(traverse=False)
        with domain.domain_context():
            dao = domain.repository_for(Account)._dao._adapter
            checked = {
                name
                for name in (
                    "defaulted",
                    "optional",
                    "required_or_none",
                    "options_limits",
                )
                if f"account.{name} !="
                in str(dao._build_filters(~Q(**{name: F("required")})))
            }
            dao.provider.close()

        assert checked == {"optional", "required_or_none", "options_limits"}
