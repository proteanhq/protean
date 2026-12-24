"""The SQL that ``exact`` and ``in`` render on a column that holds a list, set or dict."""

import pytest
from sqlalchemy import JSON, Column, Integer, String, not_
from sqlalchemy.dialects import mssql, mysql, postgresql
from sqlalchemy.dialects.mysql.mariadb import MariaDBDialect
from sqlalchemy.orm import DeclarativeBase

from protean.adapters.database.sqlalchemy import (
    MSSQLJSON,
    Exact,
    In,
    MSSQLIn,
    MySQLExact,
    MySQLIn,
    PostgresqlExact,
    PostgresqlIn,
)

pytestmark = pytest.mark.no_test_domain


class Base(DeclarativeBase):
    pass


class Row(Base):
    __tablename__ = "article"

    id = Column(Integer, primary_key=True)
    name = Column(String(36))
    tags = Column(JSON)
    copies = Column(JSON)
    document = Column(postgresql.JSONB)
    labels = Column(postgresql.ARRAY(String))
    points = Column(postgresql.ARRAY(JSON))
    marks = Column(MSSQLJSON)


def _mariadb_behind_a_mysql_uri():
    dialect = mysql.dialect()
    dialect.is_mariadb = True
    return dialect


def _sql(expression, dialect):
    return str(expression.compile(dialect=dialect))


def _expression(lookup_cls, name, value):
    return lookup_cls(name, value, database_model_cls=Row).as_expression()


class TestMySQL:
    def test_exact_casts_the_value_to_json(self):
        expression = _expression(MySQLExact, "tags", ["a"])

        assert _sql(expression, mysql.dialect()) == "article.tags = CAST(%s AS JSON)"
        assert (
            _sql(not_(expression), mysql.dialect())
            == "article.tags != CAST(%s AS JSON)"
        )

    def test_in_joins_one_comparison_per_value_with_or(self):
        expression = _expression(MySQLIn, "tags", [["a"], None, []])
        condition = (
            "(article.tags = CAST(%s AS JSON) OR article.tags = CAST(%s AS JSON))"
        )

        assert _sql(expression, mysql.dialect()) == condition
        assert _sql(not_(expression), mysql.dialect()) == f"{condition} = 0"

    def test_exact_none_matches_a_null_column(self):
        expression = _expression(MySQLExact, "tags", None)

        assert _sql(expression, mysql.dialect()) == "article.tags IS NULL"

    def test_exact_against_another_column_has_no_cast(self):
        expression = _expression(MySQLExact, "tags", Row.copies)

        assert _sql(expression, mysql.dialect()) == "article.tags = article.copies"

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

    def test_in_on_a_text_column_keeps_the_column_collation(self):
        expression = _expression(MSSQLIn, "name", ["a"])

        assert (
            _sql(expression, mssql.dialect())
            == "article.name IN (__[POSTCOMPILE_name_1])"
        )


class TestInWithNoValueToMatch:
    @pytest.mark.parametrize("value", [[], [None]])
    def test_the_condition_is_unknown_for_a_null_column(self, value):
        expression = _expression(In, "tags", value)

        assert str(expression) == "article.tags IS NULL AND 1 = NULL"

    def test_a_text_column_keeps_its_none_member(self):
        lookup = In("name", ["a", None], database_model_cls=Row)

        assert lookup.process_target() == ["a", None]


def test_a_dict_target_binds_in_json_form():
    lookup = Exact("tags", {"k": b"a"}, database_model_cls=Row)

    assert lookup.process_target() == {"k": "YQ=="}
