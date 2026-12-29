"""Sorts on nullable columns that a declared index serves on every SQL database.

SQLite, MySQL, MariaDB and SQL Server sort NULL as the smallest value. The
adapter puts a NULL-placement key before a nullable sort column so that NULL
sorts last ascending, as on PostgreSQL. On SQLite, MySQL 8.0.13 and later,
MariaDB and SQL Server, a declared ``Index`` on a nullable column gains a sort
index that holds the same key. A limited sort reads an index in order instead
of sorting every row. Live tests read the query plan the server reports for the
SQL the repository sends.
"""

from types import SimpleNamespace

import pytest
from alembic.autogenerate import produce_migrations
from alembic.operations import Operations
from alembic.operations.ops import MigrationScript, ModifyTableOps
from alembic.runtime.migration import MigrationContext
from sqlalchemy import Column, event, inspect, text
from sqlalchemy.dialects.mysql.base import MySQLDialect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.schema import CreateIndex

from protean import Aggregate, DatabaseModel, Domain, Index
from protean.adapters.database.schema_migrator.autogenerate import (
    _compare,
    configure_options,
)
from protean.adapters.database.sqlalchemy import _null_sort_dialect
from protean.exceptions import ConfigurationError, IncorrectUsageError
from protean.fields import field
from protean.port.dao import HoldBack
from protean.utils import fqn
from protean.utils.query import Q
from protean.utils.reflection import attributes
from tests.shared import (
    MARIADB_URI,
    MSSQL_URI,
    MYSQL_URI,
    POSTGRES_URI,
    provider_adapter,
)

pytestmark = pytest.mark.no_test_domain

SORT_INDEX_SERVERS = [
    pytest.param(
        ("sqlite", "sqlite:///:memory:"), id="sqlite", marks=pytest.mark.sqlite
    ),
    pytest.param(("mysql", MYSQL_URI), id="mysql", marks=pytest.mark.mysql),
    pytest.param(("mysql", MARIADB_URI), id="mariadb", marks=pytest.mark.mysql),
    pytest.param(("mssql", MSSQL_URI), id="mssql", marks=pytest.mark.mssql),
]

GENERATED_COLUMN_SERVERS = [
    pytest.param(("mysql", MARIADB_URI), id="mariadb", marks=pytest.mark.mysql),
    pytest.param(("mssql", MSSQL_URI), id="mssql", marks=pytest.mark.mssql),
]

# Enough rows that each planner prefers an index scan to a table scan.
ROW_COUNT = 2000


class Item(Aggregate, indexes=[Index("seq")]):
    seq: int | None = None
    label: str | None = field(max_length=20, default=None)


class Pair(Aggregate, indexes=[Index("a", "b")]):
    a: int | None = None
    b: int | None = None


class PairWithDescendingB(Aggregate, indexes=[Index("a", "b", desc=("b",))]):
    a: int | None = None
    b: int | None = None


class PairWithDescendingBModel(
    DatabaseModel, part_of=PairWithDescendingB, schema_name="pair"
):
    pass


class Ranked(Aggregate, indexes=[Index("rank")]):
    rank: int


class Shelved(Aggregate):
    """An identifier-ordered element for the claim and bounded-delete paths."""

    status: str | None = field(max_length=20, default=None)


def _build_domain(provider, uri, **db_options):
    domain = Domain(
        name="Null sort indexes",
        config={
            "databases": {
                "default": {"provider": provider, "database_uri": uri, **db_options}
            }
        },
    )
    try:
        domain.register(Item)
        domain.register(Pair)
        domain.register(Ranked)
        domain.register(Shelved)
        domain.init(traverse=False)
    except Exception:
        domain.close()
        raise
    return domain


@pytest.fixture
def domain_for():
    """Build a domain on a server, create its tables, and drop them afterwards."""
    built = []

    def build(server, create_tables=True, **db_options):
        provider_name, uri = server
        domain = _build_domain(provider_name, uri, **db_options)
        context = domain.domain_context()
        context.push()
        provider = provider_adapter(domain)
        for element in (Item, Pair, Ranked, Shelved):
            domain.repository_for(element)._dao
        if create_tables:
            provider._metadata.drop_all(provider._engine)
            provider._metadata.create_all(provider._engine)
        built.append((domain, context))
        return domain

    yield build

    for domain, context in reversed(built):
        provider = provider_adapter(domain)
        provider._metadata.drop_all(provider._engine)
        provider.close()
        context.pop()
        domain.close()


def _table(domain, element):
    return domain.repository_for(element)._dao.database_model_cls.__table__


def _seed(domain, element, rows):
    provider = provider_adapter(domain)
    table = _table(domain, element)
    with provider._engine.begin() as conn:
        conn.execute(table.insert(), rows)
        dialect = provider._engine.dialect.name
        if dialect in ("mysql", "mariadb"):
            conn.exec_driver_sql(f"ANALYZE TABLE {table.name}")
        elif dialect == "mssql":
            conn.exec_driver_sql(f"UPDATE STATISTICS {table.name}")


def _seed_items(domain):
    _seed(
        domain,
        Item,
        [
            {"id": f"i{n:05d}", "seq": None if n % 7 == 0 else n, "label": "x"}
            for n in range(ROW_COUNT)
        ],
    )


def _seed_pairs(domain):
    _seed(
        domain,
        Pair,
        [
            {
                "id": f"p{n:05d}",
                "a": None if n % 5 == 0 else n % 11,
                "b": None if n % 3 == 0 else n,
            }
            for n in range(ROW_COUNT)
        ],
    )


def _captured_selects(domain, run):
    """Run ``run`` and return ``(statement, parameters)`` for each statement with ``ORDER BY``."""
    engine = provider_adapter(domain)._engine
    captured = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        if "ORDER BY" in statement:
            captured.append((statement, parameters))

    event.listen(engine, "before_cursor_execute", capture)
    try:
        run()
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert captured
    return captured


def _plan(domain, statement, parameters):
    """Return the server's plan for ``statement`` as a list of text lines."""
    engine = provider_adapter(domain)._engine
    dialect = engine.dialect.name
    with engine.connect() as conn:
        if dialect == "sqlite":
            rows = conn.exec_driver_sql(
                f"EXPLAIN QUERY PLAN {statement}", parameters
            ).all()
            return [row[3] for row in rows]
        if dialect in ("mysql", "mariadb"):
            rows = conn.exec_driver_sql(f"EXPLAIN {statement}", parameters).mappings()
            return [f"key={row['key']} extra={row['Extra']}" for row in rows]
        # SQL Server returns no showplan for a prepared statement, so the
        # bound values go inline.
        for value in parameters:
            literal = str(value) if isinstance(value, int) else f"'{value}'"
            statement = statement.replace("?", literal, 1)
        cursor = conn.connection.dbapi_connection.cursor()
        cursor.execute("SET SHOWPLAN_TEXT ON")
        try:
            cursor.execute(statement)
            lines = []
            while True:
                if cursor.description is not None:
                    lines.extend(str(row[0]) for row in cursor.fetchall())
                if not cursor.nextset():
                    break
        finally:
            cursor.execute("SET SHOWPLAN_TEXT OFF")
        return lines


def _sort_steps(plan):
    """Return the plan lines that show a sort of the rows."""
    markers = ("USE TEMP B-TREE FOR ORDER BY", "Using filesort", "|--Sort(")
    return [line for line in plan if any(marker in line for marker in markers)]


def _plan_of_ordered_read(domain, element, *order):
    repo = domain.repository_for(element)
    captured = _captured_selects(
        domain, lambda: repo._dao.query.order_by(list(order)).limit(3).all()
    )
    statement, parameters = captured[0]
    return statement, _plan(domain, statement, parameters)


def _live_index_names(domain, element):
    engine = provider_adapter(domain)._engine
    table = _table(domain, element).name
    dialect = engine.dialect.name
    query = {
        "sqlite": "SELECT name FROM sqlite_master WHERE type = 'index' "
        "AND tbl_name = :t",
        "mysql": "SELECT DISTINCT index_name FROM information_schema.statistics "
        "WHERE table_schema = DATABASE() AND table_name = :t",
        "mssql": "SELECT name FROM sys.indexes WHERE object_id = OBJECT_ID(:t) "
        "AND is_primary_key = 0 AND name IS NOT NULL",
        "postgresql": "SELECT indexname FROM pg_indexes WHERE tablename = :t",
    }["mysql" if dialect == "mariadb" else dialect]
    with engine.connect() as conn:
        names = conn.execute(text(query), {"t": table}).scalars().all()
    return {name for name in names if name.startswith("ix_")}


def _live_column_names(domain, element):
    engine = provider_adapter(domain)._engine
    return {
        column["name"]
        for column in inspect(engine).get_columns(_table(domain, element).name)
    }


def _index_ddl(domain, element, name):
    engine = provider_adapter(domain)._engine
    (index,) = [ix for ix in _table(domain, element).indexes if ix.name == name]
    return str(CreateIndex(index).compile(dialect=engine.dialect)).strip()


def _ordered_seqs(domain, *order):
    return [
        item.seq
        for item in domain.repository_for(Item)
        ._dao.query.order_by(list(order))
        .limit(ROW_COUNT)
        .all()
        .items
    ]


@pytest.mark.sqlite
class TestIdentifierColumnOnSqlite:
    def test_identifier_column_is_not_null(self, domain_for):
        domain = domain_for(SORT_INDEX_SERVERS[0].values[0])
        engine = provider_adapter(domain)._engine

        columns = {c["name"]: c for c in inspect(engine).get_columns("item")}

        assert columns["id"]["nullable"] is False
        assert columns["seq"]["nullable"] is True

    def test_a_null_identifier_is_refused(self, domain_for):
        domain = domain_for(SORT_INDEX_SERVERS[0].values[0])
        engine = provider_adapter(domain)._engine

        with pytest.raises(IntegrityError, match="NOT NULL"):
            with engine.begin() as conn:
                conn.exec_driver_sql(
                    "INSERT INTO item (id, seq, label) VALUES (NULL, 1, 'x')"
                )

    @pytest.mark.parametrize("key", ["id", "-id"])
    def test_an_identifier_sort_has_no_null_key_and_reads_the_index(
        self, domain_for, key
    ):
        domain = domain_for(SORT_INDEX_SERVERS[0].values[0])
        _seed_items(domain)

        statement, plan = _plan_of_ordered_read(domain, Item, key)

        assert "CASE" not in statement
        assert plan
        assert _sort_steps(plan) == []

    def test_claim_paths_sort_an_identifier_with_no_null_key(self, domain_for):
        domain = domain_for(SORT_INDEX_SERVERS[0].values[0])
        _seed(
            domain,
            Shelved,
            [{"id": f"s{n:03d}", "status": "ready"} for n in range(10)],
        )
        dao = domain.repository_for(Shelved)._dao._adapter
        provider = provider_adapter(domain)
        hold_back = HoldBack(
            group_by=("status",),
            applies=Q(status__isnull=False),
            holds=Q(status="ready"),
            order=("id",),
            lane_of=lambda row: 0,
        )

        def run():
            with provider._session_factory() as session:
                dao.claim_candidates(
                    session, Q(status="ready"), 2, 0, ["id"], hold_back
                )
                dao.claim(session, Q(status="ready"), {"status": "x"}, 2, ["-id"])
                dao.delete_top(session, Q(), 2, "id")
                session.commit()

        statements = [s for s, _ in _captured_selects(domain, run)]

        assert len(statements) == 3
        assert all("CASE" not in statement for statement in statements)


@pytest.mark.sqlite
class TestNullSortKeyLiterals:
    def test_the_key_renders_its_values_as_literals(self, domain_for):
        domain = domain_for(SORT_INDEX_SERVERS[0].values[0])
        repo = domain.repository_for(Pair)

        ((statement, parameters),) = _captured_selects(
            domain, lambda: repo._dao.query.order_by(["a"]).limit(3).all()
        )

        assert "CASE WHEN (pair.a IS NULL) THEN 1 ELSE 0 END" in statement
        # Only the LIMIT and OFFSET are bound.
        assert len(parameters) == 2


class TestSortIndexes:
    @pytest.mark.parametrize("server", SORT_INDEX_SERVERS)
    def test_a_nullable_index_gains_a_sort_index(self, domain_for, server):
        domain = domain_for(server)

        assert _live_index_names(domain, Item) == {"ix_item_seq", "ix_item_seq_nl"}

    @pytest.mark.parametrize("server", SORT_INDEX_SERVERS)
    def test_an_index_on_required_columns_gains_no_sort_index(self, domain_for, server):
        domain = domain_for(server)

        assert _live_index_names(domain, Ranked) == {"ix_ranked_rank"}

    @pytest.mark.parametrize("server", SORT_INDEX_SERVERS)
    @pytest.mark.parametrize("key", ["seq", "-seq"])
    def test_a_limited_sort_reads_the_sort_index(self, domain_for, server, key):
        domain = domain_for(server)
        _seed_items(domain)

        _, plan = _plan_of_ordered_read(domain, Item, key)

        assert plan
        assert _sort_steps(plan) == []
        assert any("ix_item_seq_nl" in line for line in plan)

    @pytest.mark.parametrize("server", SORT_INDEX_SERVERS)
    @pytest.mark.parametrize("order", [("a", "b"), ("-a", "-b")])
    def test_a_two_column_sort_reads_the_sort_index(self, domain_for, server, order):
        domain = domain_for(server)
        _seed_pairs(domain)

        _, plan = _plan_of_ordered_read(domain, Pair, *order)

        assert plan
        assert _sort_steps(plan) == []
        assert any("ix_pair_a_b_nl" in line for line in plan)

    @pytest.mark.parametrize("server", SORT_INDEX_SERVERS)
    def test_a_filter_reads_the_plain_index(self, domain_for, server):
        domain = domain_for(server)
        _seed_items(domain)
        repo = domain.repository_for(Item)
        engine = provider_adapter(domain)._engine
        captured = []

        def capture(conn, cursor, statement, parameters, context, executemany):
            if "WHERE" in statement and "count" not in statement.lower():
                captured.append((statement, parameters))

        event.listen(engine, "before_cursor_execute", capture)
        try:
            repo._dao.query.filter(seq=5).all()
        finally:
            event.remove(engine, "before_cursor_execute", capture)

        # Every dialect also sorts the filtered rows by identifier.
        statement, parameters = captured[0]
        plan = _plan(domain, statement, parameters)
        assert any("ix_item_seq" in line and "_nl" not in line for line in plan)

    @pytest.mark.parametrize("server", SORT_INDEX_SERVERS)
    @pytest.mark.parametrize(
        "order, expected",
        [
            (("seq",), [1, 2, 3, None, None]),
            (("-seq",), [None, None, 3, 2, 1]),
        ],
    )
    def test_nulls_sort_last_ascending_and_first_descending(
        self, domain_for, server, order, expected
    ):
        domain = domain_for(server)
        repo = domain.repository_for(Item)
        for seq in (2, None, 3, 1, None):
            repo.add(Item(seq=seq))

        assert _ordered_seqs(domain, *order) == expected


@pytest.mark.sqlite
class TestSortIndexKeys:
    def test_the_sort_index_puts_each_null_key_before_its_column(self, domain_for):
        domain = domain_for(SORT_INDEX_SERVERS[0].values[0])

        assert _index_ddl(domain, Pair, "ix_pair_a_b_nl") == (
            "CREATE INDEX ix_pair_a_b_nl ON pair "
            "(CASE WHEN (a IS NULL) THEN 1 ELSE 0 END, a, "
            "CASE WHEN (b IS NULL) THEN 1 ELSE 0 END, b)"
        )

    def test_a_descending_field_sorts_its_null_key_descending(self):
        domain = Domain(
            name="Descending sort index",
            config={
                "databases": {
                    "default": {"provider": "sqlite", "database_uri": "sqlite://"}
                }
            },
        )
        try:
            domain.register(PairWithDescendingB)
            domain.register(PairWithDescendingBModel)
            domain.init(traverse=False)
            with domain.domain_context():
                ddl = _index_ddl(domain, PairWithDescendingB, "ix_pair_a_b_nl")
        finally:
            domain.close()

        assert ddl == (
            "CREATE INDEX ix_pair_a_b_nl ON pair "
            "(CASE WHEN (a IS NULL) THEN 1 ELSE 0 END, a, "
            "CASE WHEN (b IS NULL) THEN 1 ELSE 0 END DESC, b DESC)"
        )


class TestGeneratedKeyColumns:
    @pytest.mark.parametrize("server", GENERATED_COLUMN_SERVERS)
    def test_the_table_holds_a_generated_key_column(self, domain_for, server):
        domain = domain_for(server)

        assert _live_column_names(domain, Item) == {
            "id",
            "seq",
            "label",
            "_version",
            "_nl_seq",
        }

    @pytest.mark.parametrize("server", GENERATED_COLUMN_SERVERS)
    def test_the_generated_column_is_not_a_field(self, domain_for, server):
        domain = domain_for(server)
        repo = domain.repository_for(Item)
        repo.add(Item(id="one", seq=None, label="x"))

        item = repo.get("one")

        assert item.to_dict() == {"id": "one", "seq": None, "label": "x", "_version": 0}
        assert set(attributes(Item)) == {"id", "seq", "label", "_version"}
        item_ir = next(
            element
            for element in domain.to_ir()["clusters"].values()
            if element["aggregate"]["name"] == "Item"
        )["aggregate"]
        assert set(item_ir["fields"]) == {"id", "seq", "label"}

    @pytest.mark.parametrize("server", GENERATED_COLUMN_SERVERS)
    def test_the_sort_reads_the_generated_column(self, domain_for, server):
        domain = domain_for(server)

        statement, _ = _plan_of_ordered_read(domain, Item, "seq")

        assert "_nl_seq" in statement
        assert "CASE" not in statement


INNODB_SERVERS = [
    pytest.param(MYSQL_URI, id="mysql", marks=pytest.mark.mysql),
    pytest.param(MARIADB_URI, id="mariadb", marks=pytest.mark.mysql),
]


LONG_INDEX_NAME = "ix_" + "i" * 59


class ItemWithLongIndexName(Aggregate, indexes=[Index("seq", name=LONG_INDEX_NAME)]):
    seq: int | None = None
    label: str | None = field(max_length=20, default=None)


class ItemWithLongIndexNameModel(
    DatabaseModel, part_of=ItemWithLongIndexName, schema_name="item"
):
    pass


def _innodb_index_names(uri, element, model=None):
    """Create ``element``'s table on an InnoDB server and return its index names.

    With ``model``, the table takes the name that database model declares.
    """
    domain = Domain(
        name="InnoDB sort key limits",
        config={"databases": {"default": {"provider": "mysql", "database_uri": uri}}},
    )
    try:
        domain.register(element)
        if model is not None:
            domain.register(model)
        domain.init(traverse=False)
        provider = provider_adapter(domain)
        try:
            with domain.domain_context():
                domain.repository_for(element)._dao
                provider._metadata.drop_all(provider._engine)
                provider._metadata.create_all(provider._engine)
                return _live_index_names(domain, element)
        finally:
            provider._metadata.drop_all(provider._engine)
            provider.close()
    finally:
        domain.close()


def _wide_element(max_length, index):
    class Edge(Aggregate, indexes=[index]):
        slug: str | None = field(max_length=max_length, default=None)
        rank: int | None = None

    return Edge


def _many_column_element(count, index):
    return type(
        "Spread",
        (Aggregate,),
        {"__annotations__": {f"c{i}": int | None for i in range(count)}}
        | {f"c{i}": None for i in range(count)},
        indexes=[index],
    )


class TestSortIndexesWithinInnoDBLimits:
    """InnoDB caps an index at 3072 bytes and 16 key parts.

    Each sort key adds a 4-byte key part.
    """

    @pytest.mark.parametrize("uri", INNODB_SERVERS)
    def test_a_sort_index_that_fills_the_byte_cap_is_built(self, uri):
        # 765 characters take 3060 bytes, the Integer adds 4, and the two
        # sort keys add 8, for exactly 3072.
        names = _innodb_index_names(
            uri, _wide_element(765, Index("slug", "rank", name="ix_edge"))
        )

        assert names == {"ix_edge", "ix_edge_nl"}

    @pytest.mark.parametrize("uri", INNODB_SERVERS)
    def test_a_sort_index_past_the_byte_cap_is_left_out(self, uri):
        names = _innodb_index_names(
            uri, _wide_element(766, Index("slug", "rank", name="ix_edge"))
        )

        assert names == {"ix_edge"}

    @pytest.mark.parametrize("uri", INNODB_SERVERS)
    def test_a_sort_index_with_sixteen_key_parts_is_built(self, uri):
        fields = [f"c{i}" for i in range(8)]
        names = _innodb_index_names(
            uri, _many_column_element(8, Index(*fields, name="ix_spread"))
        )

        assert names == {"ix_spread", "ix_spread_nl"}

    @pytest.mark.parametrize("uri", INNODB_SERVERS)
    def test_a_sort_index_past_sixteen_key_parts_is_left_out(self, uri):
        fields = [f"c{i}" for i in range(9)]
        names = _innodb_index_names(
            uri, _many_column_element(9, Index(*fields, name="ix_spread"))
        )

        assert names == {"ix_spread"}


LONG_COLUMN = "f" * 62

Lengthy = type(
    "Lengthy",
    (Aggregate,),
    {"__annotations__": {LONG_COLUMN: int | None}, LONG_COLUMN: None},
    indexes=[Index(LONG_COLUMN, name="ix_long")],
)


class TestLongNamesOnInnoDB:
    """MySQL and MariaDB allow 64 characters in a name."""

    @pytest.mark.parametrize("uri", INNODB_SERVERS)
    def test_a_long_index_name_is_shortened(self, uri):
        names = _innodb_index_names(
            uri, ItemWithLongIndexName, ItemWithLongIndexNameModel
        )

        (sort_name,) = names - {LONG_INDEX_NAME}
        assert len(sort_name) <= 64
        assert sort_name.startswith(LONG_INDEX_NAME[:50])

    @pytest.mark.parametrize("uri", INNODB_SERVERS)
    def test_a_long_column_name_is_shortened(self, uri):
        names = _innodb_index_names(uri, Lengthy)

        assert names == {"ix_long", "ix_long_nl"}


def _mssql_index_names(element):
    """Create ``element``'s table on SQL Server and return its index names."""
    domain = Domain(
        name="SQL Server sort key limits",
        config={
            "databases": {"default": {"provider": "mssql", "database_uri": MSSQL_URI}}
        },
    )
    try:
        domain.register(element)
        domain.init(traverse=False)
        provider = provider_adapter(domain)
        try:
            with domain.domain_context():
                domain.repository_for(element)._dao
                provider._metadata.drop_all(provider._engine)
                provider._metadata.create_all(provider._engine)
                return _live_index_names(domain, element)
        finally:
            provider._metadata.drop_all(provider._engine)
            provider.close()
    finally:
        domain.close()


@pytest.mark.mssql
class TestSortIndexesWithinSqlServerLimits:
    """SQL Server caps a nonclustered index key at 1700 bytes and 32 columns.

    Each sort key adds a 4-byte key column.
    """

    def test_a_sort_index_that_fills_the_byte_cap_is_built(self):
        # 1696 one-byte characters and the 4-byte sort key take 1700 bytes.
        names = _mssql_index_names(_wide_element(1696, Index("slug", name="ix_edge")))

        assert names == {"ix_edge", "ix_edge_nl"}

    def test_a_sort_index_past_the_byte_cap_is_left_out(self):
        names = _mssql_index_names(_wide_element(1697, Index("slug", name="ix_edge")))

        assert names == {"ix_edge"}

    def test_a_sort_index_with_thirty_two_key_columns_is_built(self):
        fields = [f"c{i}" for i in range(16)]
        names = _mssql_index_names(
            _many_column_element(16, Index(*fields, name="ix_spread"))
        )

        assert names == {"ix_spread", "ix_spread_nl"}

    def test_a_sort_index_past_thirty_two_key_columns_is_left_out(self):
        fields = [f"c{i}" for i in range(17)]
        names = _mssql_index_names(
            _many_column_element(17, Index(*fields, name="ix_spread"))
        )

        assert names == {"ix_spread"}


class TestSortIndexesSwitchedOff:
    @pytest.mark.parametrize("server", SORT_INDEX_SERVERS)
    def test_only_the_plain_index_is_built(self, domain_for, server):
        domain = domain_for(server, null_sort_indexes=False)

        assert _live_index_names(domain, Item) == {"ix_item_seq"}
        assert _live_column_names(domain, Item) == {"id", "seq", "label", "_version"}

    @pytest.mark.parametrize("server", SORT_INDEX_SERVERS)
    def test_nulls_still_sort_last_ascending_and_first_descending(
        self, domain_for, server
    ):
        domain = domain_for(server, null_sort_indexes=False)
        repo = domain.repository_for(Item)
        for seq in (2, None, 1):
            repo.add(Item(seq=seq))

        assert _ordered_seqs(domain, "seq") == [1, 2, None]
        assert _ordered_seqs(domain, "-seq") == [None, 2, 1]


@pytest.mark.postgresql
class TestPostgresql:
    def test_no_sort_index_and_no_null_key(self, domain_for):
        domain = domain_for(("postgresql", POSTGRES_URI))
        repo = domain.repository_for(Item)

        ((statement, _),) = _captured_selects(
            domain, lambda: repo._dao.query.order_by(["seq"]).limit(3).all()
        )

        assert _live_index_names(domain, Item) == {"ix_item_seq"}
        assert _live_column_names(domain, Item) == {"id", "seq", "label", "_version"}
        assert "CASE" not in statement


class TestNullSortIndexesSetting:
    @pytest.mark.parametrize("value", ["false", "true", 0, 1, None, ""])
    def test_a_value_that_is_not_a_boolean_is_refused(self, value):
        with pytest.raises(ConfigurationError, match="null_sort_indexes"):
            _build_domain("sqlite", "sqlite://", null_sort_indexes=value)

    def test_the_setting_never_reaches_the_engine(self):
        domain = _build_domain("sqlite", "sqlite://", null_sort_indexes=False)
        provider = provider_adapter(domain)

        assert "null_sort_indexes" not in provider._additional_engine_args()
        provider.close()
        domain.close()


class Clashing(Aggregate, indexes=[Index("seq")]):
    seq: int | None = None
    nl_seq: int | None = None


class ClashingModel(DatabaseModel, part_of=Clashing, database_type="mssql"):
    nl_seq = Column("_nl_seq")


@pytest.mark.mssql
class TestGeneratedColumnNameClash:
    def test_a_column_with_the_generated_name_is_refused(self):
        domain = Domain(
            name="Clash",
            config={
                "databases": {
                    "default": {"provider": "mssql", "database_uri": MSSQL_URI}
                }
            },
        )
        try:
            domain.register(Clashing)
            domain.register(ClashingModel)
            domain.init(traverse=False)
            with domain.domain_context():
                with pytest.raises(IncorrectUsageError, match="_nl_seq"):
                    domain.repository_for(Clashing)._dao
        finally:
            domain.close()


class ItemWithClashingIndex(
    Aggregate, indexes=[Index("seq"), Index("label", name="ix_item_seq_nl")]
):
    seq: int | None = None
    label: str | None = field(max_length=20, default=None)


class ItemWithClashingIndexModel(
    DatabaseModel, part_of=ItemWithClashingIndex, schema_name="item"
):
    pass


class ItemWithClashingRawIndex(Aggregate, indexes=[Index("seq")]):
    seq: int | None = None
    label: str | None = field(max_length=20, default=None)


class ItemWithClashingRawIndexModel(
    DatabaseModel,
    part_of=ItemWithClashingRawIndex,
    schema_name="item",
    indexes=[
        Index.from_sql(
            "sqlite",
            "CREATE INDEX ix_item_seq_nl ON item (label)",
            name="ix_item_seq_nl",
        ),
    ],
):
    pass


@pytest.mark.sqlite
class TestSortIndexNameClash:
    def test_an_index_with_the_sort_index_name_is_refused(self):
        domain = Domain(
            name="Index clash",
            config={
                "databases": {
                    "default": {"provider": "sqlite", "database_uri": "sqlite://"}
                }
            },
        )
        try:
            domain.register(ItemWithClashingIndex)
            domain.register(ItemWithClashingIndexModel)
            domain.init(traverse=False)
            with domain.domain_context():
                with pytest.raises(IncorrectUsageError, match="ix_item_seq_nl"):
                    domain.repository_for(ItemWithClashingIndex)._dao
        finally:
            domain.close()

    def test_a_raw_index_with_the_sort_index_name_is_refused(self):
        domain = Domain(
            name="Raw index clash",
            config={
                "databases": {
                    "default": {"provider": "sqlite", "database_uri": "sqlite://"}
                }
            },
        )
        try:
            domain.register(ItemWithClashingRawIndex)
            domain.register(ItemWithClashingRawIndexModel)
            domain.init(traverse=False)
            with domain.domain_context():
                with pytest.raises(IncorrectUsageError, match="ix_item_seq_nl"):
                    domain.repository_for(ItemWithClashingRawIndex)._dao
        finally:
            domain.close()


class TestSortIndexDialect:
    def test_a_mysql_dialect_on_a_mariadb_server_builds_the_mariadb_form(self):
        dialect = SimpleNamespace(name="mysql", is_mariadb=True)

        assert _null_sort_dialect(dialect, {}) == "mariadb"

    def test_a_mysql_dialect_on_a_mysql_server_builds_the_mysql_form(self):
        dialect = SimpleNamespace(name="mysql", is_mariadb=False)

        assert _null_sort_dialect(dialect, {}) == "mysql"

    def test_postgresql_builds_none(self):
        dialect = SimpleNamespace(name="postgresql")

        assert _null_sort_dialect(dialect, {}) is None

    def test_the_switch_builds_none(self):
        dialect = SimpleNamespace(name="sqlite")

        assert _null_sort_dialect(dialect, {"null_sort_indexes": False}) is None

    @pytest.mark.parametrize("version", [(8, 0, 12), (5, 7, 44)])
    def test_a_mysql_server_before_8_0_13_builds_none(self, version):
        dialect = SimpleNamespace(
            name="mysql", is_mariadb=False, server_version_info=version
        )

        assert _null_sort_dialect(dialect, {}) is None

    @pytest.mark.parametrize("version", [(8, 0, 13), (8, 4, 3), None])
    def test_mysql_8_0_13_or_an_unknown_version_builds_the_mysql_form(self, version):
        dialect = SimpleNamespace(
            name="mysql", is_mariadb=False, server_version_info=version
        )

        assert _null_sort_dialect(dialect, {}) == "mysql"

    @pytest.mark.parametrize("version", [(5, 5, 5), (10, 3, 0), (11, 4, 2)])
    def test_mariadb_builds_the_mariadb_form_at_any_version(self, version):
        dialect = SimpleNamespace(
            name="mysql", is_mariadb=True, server_version_info=version
        )

        assert _null_sort_dialect(dialect, {}) == "mariadb"


class TestOldMySQLServer:
    @pytest.mark.parametrize(
        "version, mariadb, expected_indexes",
        [
            ((8, 0, 12), False, {"ix_item_seq"}),
            ((8, 0, 13), False, {"ix_item_seq", "ix_item_seq_nl"}),
            (None, False, {"ix_item_seq", "ix_item_seq_nl"}),
            ((10, 3, 0), True, {"ix_item_seq", "ix_item_seq_nl"}),
        ],
        ids=["before-8.0.13", "8.0.13", "unknown", "mariadb"],
    )
    def test_the_model_matches_the_server_version(
        self, version, mariadb, expected_indexes, monkeypatch
    ):
        domain = Domain(
            name="MySQL sort index versions",
            config={
                "databases": {
                    "default": {
                        "provider": "mysql",
                        "database_uri": "mysql+pymysql://protean@localhost:1/protean",
                    }
                }
            },
        )
        try:
            domain.register(Item)
            domain._init(traverse=False, connect=False)
            provider = provider_adapter(domain)
            assert fqn(Item) not in provider._database_model_classes
            if mariadb:
                provider._engine.dialect._set_mariadb(True, version)
            else:
                provider._engine.dialect.server_version_info = version

            class ConnectionAttempted(Exception):
                """Stop the positive control before it reaches the database."""

            connection_attempts = []

            def record_connection(*_args, **_kwargs):
                connection_attempts.append("connect")
                raise ConnectionAttempted

            monkeypatch.setattr(provider._engine.dialect, "connect", record_connection)
            with domain.domain_context():
                model = domain.repository_for(Item)._dao.database_model_cls

            assert connection_attempts == []
            assert {index.name for index in model.__table__.indexes} == expected_indexes

            with pytest.raises(ConnectionAttempted):
                provider._engine.raw_connection()
            assert connection_attempts == ["connect"]
        finally:
            domain.close()


@pytest.mark.mysql
class TestMySQLServerVersionDuringInit:
    def test_init_reads_the_version_before_building_models(
        self, domain_for, monkeypatch
    ):
        monkeypatch.setattr(
            MySQLDialect,
            "_get_server_version_info",
            lambda _dialect, _connection: (8, 0, 12),
        )

        domain = domain_for(("mysql", MYSQL_URI))

        assert _live_index_names(domain, Item) == {"ix_item_seq"}


def _differences(domain):
    provider = provider_adapter(domain)
    with provider._engine.connect() as conn:
        context = MigrationContext.configure(
            conn,
            opts=configure_options(
                provider._metadata, provider._engine.dialect.name, conn
            ),
        )
        return _compare(context, provider._metadata)


def _upgrade(domain, downgrade=False):
    """Generate a migration for the domain's tables and apply its upgrade.

    When ``downgrade`` is set, apply its downgrade after the upgrade.
    """
    provider = provider_adapter(domain)
    with provider._engine.connect() as conn:
        options = configure_options(
            provider._metadata, provider._engine.dialect.name, conn
        )
        context = MigrationContext.configure(conn, opts=options)
        produced = produce_migrations(context, provider._metadata)
        script = MigrationScript("rev", produced.upgrade_ops, produced.downgrade_ops)
        options["process_revision_directives"](context, None, [script])
        operations = Operations(context)
        steps = [script.upgrade_ops] + ([script.downgrade_ops] if downgrade else [])
        for step in steps:
            pending = list(step.ops)
            assert pending
            while pending:
                op = pending.pop(0)
                if isinstance(op, ModifyTableOps):
                    with operations.batch_alter_table(
                        op.table_name, schema=op.schema
                    ) as batch:
                        for child in op.ops:
                            batch.invoke(child)
                else:
                    operations.invoke(op)
        conn.commit()


class TestSchemaMigrations:
    @pytest.mark.parametrize("server", SORT_INDEX_SERVERS)
    def test_a_migration_adds_the_sort_index_to_an_existing_table(
        self, domain_for, server, tmp_path
    ):
        if server[0] == "sqlite":
            # The two domains must share one database.
            server = ("sqlite", f"sqlite:///{tmp_path / 'migrate.db'}")
        # The second domain registers the same classes, so the first closes.
        domain_for(server, null_sort_indexes=False).close()
        domain = domain_for(server, create_tables=False)
        assert "add_index item.ix_item_seq_nl" in _differences(domain)

        _upgrade(domain)

        assert _differences(domain) == []
        assert "ix_item_seq_nl" in _live_index_names(domain, Item)

    @pytest.mark.parametrize("server", SORT_INDEX_SERVERS)
    def test_a_table_with_its_sort_indexes_has_no_differences(self, domain_for, server):
        domain = domain_for(server)

        assert _differences(domain) == []

    @pytest.mark.parametrize("server", SORT_INDEX_SERVERS)
    def test_a_migration_that_creates_a_table_creates_its_sort_index(
        self, domain_for, server
    ):
        domain = domain_for(server, create_tables=False)
        provider = provider_adapter(domain)
        provider._metadata.drop_all(provider._engine)

        _upgrade(domain)

        assert _live_index_names(domain, Item) == {"ix_item_seq", "ix_item_seq_nl"}
        assert _differences(domain) == []

    @pytest.mark.parametrize("server", SORT_INDEX_SERVERS)
    def test_switching_off_drops_the_sort_index(self, domain_for, server, tmp_path):
        if server[0] == "sqlite":
            server = ("sqlite", f"sqlite:///{tmp_path / 'switch.db'}")
        domain_for(server).close()
        domain = domain_for(server, create_tables=False, null_sort_indexes=False)
        assert "remove_index item.ix_item_seq_nl" in _differences(domain)

        _upgrade(domain)

        assert _differences(domain) == []
        assert _live_index_names(domain, Item) == {"ix_item_seq"}


class Stock(Aggregate, indexes=[Index("seq")]):
    seq: int | None = None
    label: str | None = field(max_length=20, default=None)


class StockModel(DatabaseModel, part_of=Stock, schema_name="stock"):
    pass


class StockWithoutSeq(Aggregate):
    label: str | None = field(max_length=20, default=None)


class StockWithoutSeqModel(DatabaseModel, part_of=StockWithoutSeq, schema_name="stock"):
    pass


class StockWithNote(Aggregate):
    seq: int | None = None
    label: str | None = field(max_length=20, default=None)
    note: str | None = field(max_length=20, default=None)


class StockWithNoteModel(DatabaseModel, part_of=StockWithNote, schema_name="stock"):
    pass


MANUAL_NULL_KEY_INDEX = Index.from_sql(
    "sqlite",
    "CREATE INDEX ix_manual_nl ON stock (CASE WHEN seq IS NULL THEN 1 ELSE 0 END, seq)",
)


class StockWithRawIndex(Aggregate):
    seq: int | None = None
    label: str | None = field(max_length=20, default=None)


class StockWithRawIndexModel(
    DatabaseModel,
    part_of=StockWithRawIndex,
    schema_name="stock",
    indexes=[MANUAL_NULL_KEY_INDEX],
):
    pass


class StockWithRawAndLabelIndexes(Aggregate, indexes=[Index("label")]):
    seq: int | None = None
    label: str | None = field(max_length=20, default=None)


class StockWithRawAndLabelIndexesModel(
    DatabaseModel,
    part_of=StockWithRawAndLabelIndexes,
    schema_name="stock",
    indexes=[MANUAL_NULL_KEY_INDEX],
):
    pass


def _stock_domain(uri, element, model):
    domain = Domain(
        name="Stock",
        config={"databases": {"default": {"provider": "sqlite", "database_uri": uri}}},
    )
    try:
        domain.register(element)
        domain.register(model)
        domain.init(traverse=False)
    except Exception:
        domain.close()
        raise
    return domain


@pytest.mark.sqlite
class TestStaleSortIndexesOnSqlite:
    @pytest.fixture
    def stock_domain(self, tmp_path):
        uri = f"sqlite:///{tmp_path / 'stock.db'}"
        built = []

        def build(element, model, create_tables=False):
            domain = _stock_domain(uri, element, model)
            context = domain.domain_context()
            context.push()
            domain.repository_for(element)._dao
            if create_tables:
                provider = provider_adapter(domain)
                provider._metadata.create_all(provider._engine)
            built.append((domain, context))
            return domain

        yield build

        for domain, context in reversed(built):
            provider_adapter(domain).close()
            context.pop()
            domain.close()

    def test_the_downgrade_of_a_removed_field_restores_its_sort_index(
        self, stock_domain
    ):
        before = stock_domain(Stock, StockModel, create_tables=True)
        after = stock_domain(StockWithoutSeq, StockWithoutSeqModel)

        _upgrade(after, downgrade=True)

        assert _live_index_names(before, Stock) == {
            "ix_stock_seq",
            "ix_stock_seq_nl",
        }
        assert "seq" in _live_column_names(before, Stock)

    def test_a_downgrade_that_copies_the_table_restores_the_sort_index_once(
        self, stock_domain
    ):
        before = stock_domain(Stock, StockModel, create_tables=True)
        after = stock_domain(StockWithNote, StockWithNoteModel)

        _upgrade(after, downgrade=True)

        assert _live_index_names(before, Stock) == {
            "ix_stock_seq",
            "ix_stock_seq_nl",
        }
        assert "note" not in _live_column_names(before, Stock)

    def test_an_unnamed_raw_index_with_a_null_key_is_kept(self, stock_domain):
        stock_domain(
            StockWithRawIndex, StockWithRawIndexModel, create_tables=True
        ).close()
        domain = stock_domain(
            StockWithRawAndLabelIndexes, StockWithRawAndLabelIndexesModel
        )

        _upgrade(domain)

        assert "ix_manual_nl" in _live_index_names(domain, StockWithRawAndLabelIndexes)
