"""The SQL that ``exact`` and ``in`` render on a column that holds a list, set or dict."""

import pytest
from sqlalchemy import (
    JSON,
    Column,
    Integer,
    String,
    Text,
    TypeDecorator,
    create_mock_engine,
    not_,
    orm,
    select,
)
from sqlalchemy.dialects import mssql, mysql, postgresql, sqlite
from sqlalchemy.dialects.mysql.mariadb import MariaDBDialect
from sqlalchemy.orm import DeclarativeBase

from protean.adapters.database.sqlalchemy import (
    MSSQLJSON,
    Exact,
    In,
    MssqlDatabase,
    MSSQLExact,
    MSSQLIn,
    MysqlDatabase,
    MySQLExact,
    MySQLIn,
    PostgresqlDatabase,
    PostgresqlExact,
    PostgresqlIn,
    SADatabase,
    SqliteDatabase,
)

pytestmark = pytest.mark.no_test_domain


class Base(DeclarativeBase):
    pass


class Row(Base):
    __tablename__ = "article"

    id = Column(Integer, primary_key=True)
    name = Column(String(36))
    # An optional list field stores ``None`` as SQL ``NULL``. A dict field and a
    # required optional list field store it as JSON ``null``.
    tags = Column(JSON(none_as_null=True))
    copies = Column(JSON(none_as_null=True))
    settings = Column(JSON)
    document = Column(postgresql.JSONB)
    labels = Column(postgresql.ARRAY(String))
    points = Column(postgresql.ARRAY(JSON))
    marks = Column(MSSQLJSON)


class DecoratedJSON(TypeDecorator):
    impl = JSON
    cache_ok = True


class TwiceDecoratedJSON(TypeDecorator):
    impl = DecoratedJSON
    cache_ok = True


class DecoratedServerJSON(TypeDecorator):
    impl = MSSQLJSON
    cache_ok = True


def _model_on(uri):
    """Return a model on the database of ``uri``, with column types that depend on it."""

    class ModelBase(DeclarativeBase):
        pass

    json_or_jsonb = JSON(none_as_null=True).with_variant(
        postgresql.JSONB(none_as_null=True), "postgresql"
    )

    class Model(ModelBase):
        __tablename__ = "article"

        engine = create_mock_engine(uri, executor=None)

        id = Column(Integer, primary_key=True)
        variant = Column(json_or_jsonb)
        decorated = Column(DecoratedJSON(none_as_null=True))
        twice_decorated = Column(TwiceDecoratedJSON(none_as_null=True))
        text_or_json = Column(Text().with_variant(JSON(none_as_null=True), "mysql"))
        jsonb_items = Column(postgresql.ARRAY(json_or_jsonb))
        decorated_items = Column(postgresql.ARRAY(DecoratedJSON))
        server_json = Column(DecoratedServerJSON)

    return Model


def _mariadb_behind_a_mysql_uri():
    dialect = mysql.dialect()
    dialect.is_mariadb = True
    return dialect


def _sql(expression, dialect):
    return str(expression.compile(dialect=dialect))


def _expression(lookup_cls, name, value, model=Row):
    return lookup_cls(name, value, database_model_cls=model).as_expression()


class TestMySQL:
    def test_exact_casts_the_value_to_json(self):
        expression = _expression(MySQLExact, "tags", ["a"])

        assert _sql(expression, mysql.dialect()) == "article.tags = CAST(%s AS JSON)"
        assert (
            _sql(not_(expression), mysql.dialect())
            == "article.tags != CAST(%s AS JSON)"
        )

    def test_in_joins_one_comparison_per_value_with_or(self):
        expression = _expression(MySQLIn, "tags", [["a"], []])
        condition = (
            "(article.tags = CAST(%s AS JSON) OR article.tags = CAST(%s AS JSON))"
        )

        assert _sql(expression, mysql.dialect()) == condition
        assert _sql(not_(expression), mysql.dialect()) == f"{condition} = 0"

    @pytest.mark.parametrize(
        "name", ["variant", "decorated", "twice_decorated", "text_or_json"]
    )
    @pytest.mark.parametrize("aliased", [False, True])
    def test_a_type_that_becomes_json_on_mysql_gets_the_cast(self, name, aliased):
        model = _model_on("mysql+pymysql://")
        if aliased:
            model = orm.aliased(model, name="article")

        exact = _expression(MySQLExact, name, ["a"], model)
        within = _expression(MySQLIn, name, [["a"]], model)

        assert _sql(exact, mysql.dialect()) == f"article.{name} = CAST(%s AS JSON)"
        assert _sql(within, mysql.dialect()) == f"(article.{name} = CAST(%s AS JSON))"

    def test_a_dict_binds_in_json_form_on_a_type_that_becomes_json(self):
        model = _model_on("mysql+pymysql://")
        expression = _expression(MySQLExact, "text_or_json", {"k": b"a"}, model)

        [bound] = expression.compile(dialect=mysql.dialect()).params.values()

        assert bound == {"k": "YQ=="}

    @pytest.mark.parametrize("number", [float("nan"), float("inf"), float("-inf")])
    def test_a_number_json_cannot_write_matches_no_row(self, number):
        no_row = "article.tags IS NULL AND 1 = NULL"
        exact = _expression(MySQLExact, "tags", [number])
        within = _expression(MySQLIn, "tags", [[number]])
        mixed = _expression(MySQLIn, "tags", [[number], [1.5]])

        assert _sql(exact, mysql.dialect()) == no_row
        assert _sql(within, mysql.dialect()) == no_row
        assert _sql(mixed, mysql.dialect()) == "(article.tags = CAST(%s AS JSON))"

    def test_exact_none_matches_a_null_column(self):
        expression = _expression(MySQLExact, "tags", None)

        assert _sql(expression, mysql.dialect()) == "article.tags IS NULL"

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (Row.copies, "article.copies"),
            (Row.__table__.c.copies, "article.copies"),
            (
                select(Row.copies).scalar_subquery(),
                "(SELECT article.copies \nFROM article)",
            ),
        ],
        ids=["attribute", "column", "subquery"],
    )
    def test_exact_against_sql_has_no_cast(self, value, expected):
        expression = _expression(MySQLExact, "tags", value)

        assert _sql(expression, mysql.dialect()) == f"article.tags = {expected}"

    @pytest.mark.parametrize(
        ("lookup_cls", "value", "expected"),
        [
            (MySQLExact, "a", "article.name = %s"),
            (MySQLIn, ["a"], "article.name IN (__[POSTCOMPILE_name_1])"),
        ],
    )
    def test_a_text_column_has_no_cast(self, lookup_cls, value, expected):
        expression = _expression(lookup_cls, "name", value)

        assert _sql(expression, mysql.dialect()) == expected


@pytest.mark.parametrize(
    "dialect",
    [MariaDBDialect(), _mariadb_behind_a_mysql_uri()],
    ids=["mariadb-uri", "mysql-uri"],
)
class TestMariaDB:
    def test_exact_compares_the_json_text(self, dialect):
        expression = _expression(MySQLExact, "tags", ["a"])

        assert _sql(expression, dialect) == "article.tags = %s"

    def test_in_compares_the_json_text(self, dialect):
        expression = _expression(MySQLIn, "tags", [["a"], ["b"]])

        assert _sql(expression, dialect) == "(article.tags IN (__[POSTCOMPILE_tags_1]))"


class TestPostgreSQL:
    @pytest.mark.parametrize("name", ["tags", "points"])
    @pytest.mark.parametrize(
        ("lookup_cls", "lookup", "value"),
        [
            (PostgresqlExact, "exact", [{"x": 1}]),
            (PostgresqlIn, "in", [[{"x": 1}]]),
            (PostgresqlIn, "in", [None]),
            (PostgresqlExact, "exact", "a"),
            (PostgresqlIn, "in", ["a"]),
        ],
    )
    def test_a_json_column_raises(self, name, lookup_cls, lookup, value):
        with pytest.raises(NotImplementedError) as raised:
            _expression(lookup_cls, name, value)

        assert f"`{lookup}` on `{name}`" in str(raised.value)
        assert "no equality operator" in str(raised.value)

    @pytest.mark.parametrize("name", ["tags", "points"])
    def test_exact_none_matches_a_null_column(self, name):
        expression = _expression(PostgresqlExact, name, None)

        assert _sql(expression, postgresql.dialect()) == f"article.{name} IS NULL"

    @pytest.mark.parametrize(
        "name", ["decorated", "twice_decorated", "decorated_items"]
    )
    @pytest.mark.parametrize(
        ("lookup_cls", "value"), [(PostgresqlExact, ["a"]), (PostgresqlIn, [["a"]])]
    )
    def test_a_decorated_json_type_raises(self, name, lookup_cls, value):
        model = _model_on("postgresql+psycopg://")

        with pytest.raises(NotImplementedError, match="no equality operator"):
            _expression(lookup_cls, name, value, model)

    @pytest.mark.parametrize("name", ["variant", "jsonb_items"])
    def test_a_type_that_becomes_jsonb_compares(self, name):
        model = _model_on("postgresql+psycopg://")

        exact = _expression(PostgresqlExact, name, ["a"], model)
        within = _expression(PostgresqlIn, name, [["a"]], model)

        assert _sql(exact, postgresql.dialect()).startswith(f"article.{name} = ")
        assert _sql(within, postgresql.dialect()).startswith(f"article.{name} IN ")

    @pytest.mark.parametrize("name", ["document", "labels", "name"])
    def test_a_column_with_an_equality_operator_compares(self, name):
        value = "a" if name == "name" else ["a"]

        exact = _sql(_expression(PostgresqlExact, name, value), postgresql.dialect())
        within = _sql(_expression(PostgresqlIn, name, [value]), postgresql.dialect())

        assert exact.startswith(f"article.{name} = ")
        assert within.startswith(f"article.{name} IN ")


class TestSQLServer:
    def test_in_compares_json_text_with_a_case_sensitive_collation(self):
        expression = _expression(MSSQLIn, "marks", [["a"]])

        assert _sql(expression, mssql.dialect()) == (
            "(article.marks COLLATE Latin1_General_CS_AS) IN (__[POSTCOMPILE_param_1])"
        )

    def test_a_decorated_json_column_leaves_none_out(self):
        model = _model_on("mssql+pyodbc://")
        lookup = MSSQLIn("server_json", [["a"], None], database_model_cls=model)

        assert lookup.process_target() == [["a"]]
        assert "Latin1_General_CS_AS" in _sql(lookup.as_expression(), mssql.dialect())

    def test_in_on_a_text_column_keeps_the_column_collation(self):
        expression = _expression(MSSQLIn, "name", ["a"])

        assert (
            _sql(expression, mssql.dialect())
            == "article.name IN (__[POSTCOMPILE_name_1])"
        )


class TestInWithNoValueToMatch:
    @pytest.mark.parametrize("name", ["tags", "labels", "marks"])
    @pytest.mark.parametrize("value", [[], [None]])
    def test_the_condition_is_unknown_for_a_null_column(self, name, value):
        expression = _expression(In, name, value)

        assert str(expression) == f"article.{name} IS NULL AND 1 = NULL"

    def test_a_text_column_keeps_its_none_member(self):
        lookup = In("name", ["a", None], database_model_cls=Row)

        assert lookup.process_target() == ["a", None]


class TestAColumnThatStoresJSONNull:
    """The condition is unknown for a row that holds JSON ``null``."""

    @pytest.mark.parametrize(
        ("lookup_cls", "value", "condition"),
        [
            (Exact, ["a"], "article.settings = ?"),
            (In, [["a"]], "article.settings IN (__[POSTCOMPILE_settings_1])"),
            (In, [None, ["a"]], "article.settings IN (__[POSTCOMPILE_settings_1])"),
            (In, [], "article.settings IS NULL AND 1 = NULL"),
            (In, [None], "article.settings IS NULL AND 1 = NULL"),
        ],
    )
    def test_any_value_adds_the_json_null_condition(self, lookup_cls, value, condition):
        compiled = _expression(lookup_cls, "settings", value).compile(
            dialect=sqlite.dialect()
        )

        assert str(compiled) == f"{condition} OR article.settings = ? AND 1 = NULL"
        assert compiled.params["param_1"] is None

    @pytest.mark.parametrize(
        ("lookup_cls", "value", "condition"),
        [
            (MySQLExact, ["a"], "article.settings = CAST(%s AS JSON)"),
            (MySQLExact, [float("nan")], "article.settings IS NULL AND 1 = NULL"),
            (MySQLIn, [["a"]], "(article.settings = CAST(%s AS JSON)) = 1"),
            (MySQLIn, [None, ["a"]], "(article.settings = CAST(%s AS JSON)) = 1"),
            (MySQLIn, [], "article.settings IS NULL AND 1 = NULL"),
        ],
    )
    def test_mysql_casts_the_json_null(self, lookup_cls, value, condition):
        expression = _expression(lookup_cls, "settings", value)

        assert _sql(expression, mysql.dialect()) == (
            f"{condition} OR article.settings = CAST(%s AS JSON) AND 1 = NULL"
        )

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (None, "article.settings IS NULL"),
            (Row.copies, "article.settings = article.copies"),
            (
                select(Row.copies).scalar_subquery(),
                "article.settings = (SELECT article.copies \nFROM article)",
            ),
        ],
    )
    def test_exact_against_none_or_sql_adds_no_condition(self, value, expected):
        assert _sql(_expression(Exact, "settings", value), sqlite.dialect()) == expected


@pytest.mark.parametrize(
    ("provider_cls", "exact", "within"),
    [
        (SADatabase, Exact, In),
        (SqliteDatabase, Exact, In),
        (MysqlDatabase, MySQLExact, MySQLIn),
        (PostgresqlDatabase, PostgresqlExact, PostgresqlIn),
        (MssqlDatabase, MSSQLExact, MSSQLIn),
    ],
)
def test_each_provider_registers_its_own_lookups(provider_cls, exact, within):
    lookups = provider_cls.get_lookups()

    assert lookups["exact"] is exact
    assert lookups["in"] is within


def test_a_dict_target_binds_in_json_form():
    lookup = Exact("tags", {"k": b"a"}, database_model_cls=Row)

    assert lookup.process_target() == {"k": "YQ=="}
