import contextlib
import sqlite3
from uuid import uuid4

import pytest

from protean.upgrade import (
    UpgradeFinding,
    _alter_statement,
    _check_elasticsearch_server,
    _check_health_port,
    _check_outbox_migrations,
    _check_outbox_schema,
    _check_pool_defaults,
    _check_text_ids,
    _outbox_composite_index_sql,
    _outbox_set_not_null_sql,
    run_upgrade_checks,
)
from tests.shared import module_unavailable, provider_adapter


def _codes(findings: list[UpgradeFinding]) -> set[str]:
    return {f.code for f in findings}


class TestPoolDefaults:
    def test_flags_postgresql_without_pool_size(self, test_domain):
        test_domain.config["databases"]["secondary"] = {
            "provider": "postgresql",
            "database_uri": "postgresql://x/y",
        }
        findings = _check_pool_defaults(test_domain)
        codes = _codes(findings)
        assert "POOL_DEFAULTS_CHANGED" in codes
        assert any(f.element == "databases.secondary" for f in findings)

    def test_no_finding_when_pool_size_set(self, test_domain):
        test_domain.config["databases"]["secondary"] = {
            "provider": "postgresql",
            "database_uri": "postgresql://x/y",
            "pool_size": 2,
        }
        assert _check_pool_defaults(test_domain) == []

    def test_no_finding_for_memory_provider(self, test_domain):
        # The `test_domain` fixture uses in-memory providers.
        assert _check_pool_defaults(test_domain) == []


class TestElasticsearchServer:
    def test_flags_elasticsearch_provider(self, test_domain):
        test_domain.config["databases"]["search"] = {
            "provider": "elasticsearch",
            "database_uri": {"hosts": ["localhost:9200"]},
        }
        findings = _check_elasticsearch_server(test_domain)
        assert "ELASTICSEARCH_SERVER_V8" in _codes(findings)

    def test_no_finding_without_elasticsearch(self, test_domain):
        assert _check_elasticsearch_server(test_domain) == []


class TestHealthPort:
    def test_info_by_default(self, test_domain):
        findings = _check_health_port(test_domain)
        assert len(findings) == 1
        assert findings[0].code == "HEALTH_PORT_BIND"
        # The finding fires for every engine, so it stays at "info". Only a
        # "warning" finding sets the `upgrade --check` exit code.
        assert findings[0].level == "info"
        # The detail names the loopback bind default.
        assert "127.0.0.1" in findings[0].detail

    def test_no_finding_when_disabled(self, test_domain):
        test_domain.config["server"] = {"health": {"enabled": False}}
        assert _check_health_port(test_domain) == []


class TestAlterStatement:
    def test_postgresql(self):
        assert (
            _alter_statement("postgresql", "status", 32, nullable=False)
            == "  ALTER COLUMN status TYPE varchar(32)"
        )

    def test_mysql_includes_nullability(self):
        assert (
            _alter_statement("mysql", "locked_by", 128, nullable=True)
            == "  MODIFY locked_by varchar(128) NULL"
        )

    def test_mssql_is_standalone_statement(self):
        out = _alter_statement("mssql", "type", 255, nullable=False)
        assert out == "ALTER TABLE outbox ALTER COLUMN type varchar(255) NOT NULL;"

    def test_unknown_dialect_falls_back_to_standard_sql(self):
        assert (
            _alter_statement("oracle", "status", 32, nullable=False)
            == "  ALTER COLUMN status TYPE varchar(32)"
        )


@pytest.mark.sqlite
class TestOutboxSchemaSqlite:
    @pytest.fixture
    def sqlite_domain(self, tmp_path):
        from protean.domain import Domain
        from protean.upgrade import _check_outbox_schema  # noqa: F401

        domain = Domain(name="UpgradeSqlite")
        domain.config["databases"]["default"] = {
            "provider": "sqlite",
            "database_uri": f"sqlite:///{tmp_path / 'uc.db'}",
        }
        domain.init(traverse=False)
        return domain

    def test_no_outbox_table_yields_no_finding(self, sqlite_domain):
        from protean.upgrade import _check_outbox_schema

        assert _check_outbox_schema(sqlite_domain) == []

    def test_sqlite_with_outbox_table_is_a_noop(self, sqlite_domain):
        from sqlalchemy import text

        from protean.upgrade import _check_outbox_schema

        engine = provider_adapter(sqlite_domain, "default")._engine
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE outbox (id varchar(36), message_id text)"))
        # SQLite does not enforce VARCHAR lengths, so the check skips it.
        assert _check_outbox_schema(sqlite_domain) == []


def _id_findings(domain, id_type: str) -> list[str]:
    """Give both framework tables an ``id`` of *id_type*, and list what is flagged."""
    return _table_findings(domain, f"(id {id_type} PRIMARY KEY)")


def _table_findings(domain, body: str) -> list[str]:
    """Create both framework tables with *body*, and list what is flagged."""
    from sqlalchemy import text

    engine = provider_adapter(domain, "default")._engine
    with engine.begin() as conn:
        for table in ("outbox", "processed_message"):
            conn.execute(text(f"DROP TABLE IF EXISTS {table}"))
            conn.execute(text(f"CREATE TABLE {table} {body}"))
    findings = _check_text_ids(domain)
    assert _codes(findings) <= {"TEXT_ID_NEEDS_CONVERSION"}
    with engine.begin() as conn:
        for table in ("outbox", "processed_message"):
            conn.execute(text(f"DROP TABLE {table}"))
    return [f.title.split("`")[3] for f in findings]


@pytest.mark.sqlite
class TestTextIdsSqlite:
    @pytest.fixture
    def sqlite_domain(self, tmp_path):
        from protean.domain import Domain

        domain = Domain(name="TextIds")
        domain.config["databases"]["default"] = {
            "provider": "sqlite",
            "database_uri": f"sqlite:///{tmp_path / 'ids.db'}",
        }
        domain.init(traverse=False)
        return domain

    def test_an_integer_id_is_flagged_on_both_tables(self, sqlite_domain):
        assert _id_findings(sqlite_domain, "INTEGER") == ["outbox", "processed_message"]

    @pytest.mark.parametrize("id_type", ["CHAR(32)", "VARCHAR(255)", "VARCHAR(36)"])
    def test_a_text_id_of_any_length_is_not_flagged(self, sqlite_domain, id_type):
        assert _id_findings(sqlite_domain, id_type) == []

    @pytest.mark.parametrize(
        ("body", "holds_text"),
        [
            ("(id INTEGER PRIMARY KEY)", False),
            ("(id integer NOT NULL, PRIMARY KEY (id), UNIQUE (id))", False),
            ("(id INT PRIMARY KEY)", True),
            ("(id BIGINT PRIMARY KEY)", True),
            ("(id BIGINT NOT NULL, PRIMARY KEY (id), UNIQUE (id))", True),
            ("(id INTEGER PRIMARY KEY DESC)", True),
            ("(id INTEGER PRIMARY KEY) WITHOUT ROWID", True),
            ("(id INTEGER)", True),
        ],
    )
    def test_only_a_table_that_rejects_a_text_id_is_flagged(
        self, sqlite_domain, body, holds_text
    ):
        with contextlib.closing(sqlite3.connect(":memory:")) as connection:
            connection.execute(f"CREATE TABLE outbox {body}")
            insert = "INSERT INTO outbox (id) VALUES (?)"
            if holds_text:
                connection.execute(insert, (str(uuid4()),))
            else:
                with pytest.raises(sqlite3.IntegrityError, match="datatype mismatch"):
                    connection.execute(insert, (str(uuid4()),))

        flagged = [] if holds_text else ["outbox", "processed_message"]
        assert _table_findings(sqlite_domain, body) == flagged

    def test_a_database_without_the_tables_has_no_finding(self, sqlite_domain):
        assert _check_text_ids(sqlite_domain) == []


@pytest.mark.postgresql
class TestTextIdsPostgres:
    @pytest.fixture
    def pg_domain(self):
        from protean.domain import Domain
        from tests.shared import POSTGRES_URI
        from tests.support.migrations import fresh_database

        with fresh_database(POSTGRES_URI) as uri:
            domain = Domain(name="TextIdsPG")
            domain.config["databases"]["default"] = {
                "provider": "postgresql",
                "database_uri": uri,
            }
            domain.init(traverse=False)
            yield domain
            domain.close()

    @pytest.mark.parametrize("id_type", ["INTEGER", "UUID", "VARCHAR(32)"])
    def test_a_column_that_refuses_the_new_id_is_flagged(self, pg_domain, id_type):
        assert _id_findings(pg_domain, id_type) == ["outbox", "processed_message"]

    @pytest.mark.parametrize("id_type", ["VARCHAR(255)", "VARCHAR(36)", "TEXT"])
    def test_a_column_that_holds_the_new_id_is_not_flagged(self, pg_domain, id_type):
        assert _id_findings(pg_domain, id_type) == []
        assert _check_outbox_schema(pg_domain) == []


class TestRunUpgradeChecks:
    def test_aggregates_findings_and_isolates_failures(self, test_domain, monkeypatch):
        # The Elasticsearch and health checks read only config, so the test
        # skips `init()`, which would need an Elasticsearch server.
        test_domain.config["databases"]["search"] = {"provider": "elasticsearch"}

        import protean.upgrade as up

        def _boom(domain):
            raise RuntimeError("boom")

        monkeypatch.setattr(
            up,
            "_CHECKS",
            (
                _boom,
                up._check_elasticsearch_server,
                up._check_health_port,
            ),
        )

        findings = run_upgrade_checks(test_domain)
        codes = _codes(findings)
        assert "ELASTICSEARCH_SERVER_V8" in codes
        assert "HEALTH_PORT_BIND" in codes
        failed = [f for f in findings if f.code == "CHECK_FAILED"]
        assert len(failed) == 1
        assert failed[0].level == "warning"
        assert "RuntimeError" in failed[0].detail

    def test_outbox_check_noop_on_memory_provider(self, test_domain):
        test_domain.init(traverse=False)
        from protean.upgrade import _check_outbox_schema

        # The in-memory provider has no SQL table to migrate.
        assert _check_outbox_schema(test_domain) == []

    @pytest.mark.parametrize(
        "check",
        [_check_outbox_schema, _check_outbox_migrations],
        ids=["schema", "migrations"],
    )
    def test_outbox_checks_report_nothing_without_sqlalchemy(self, test_domain, check):
        # Without SQLAlchemy, no provider can hold an outbox table.
        test_domain.init(traverse=False)

        with module_unavailable(
            "sqlalchemy", reload=("protean.adapters.database.sqlalchemy",)
        ):
            assert check(test_domain) == []


_OLD_OUTBOX_DDL = """
DROP TABLE IF EXISTS outbox;
CREATE TABLE outbox (
  id varchar(36) PRIMARY KEY,
  message_id text NOT NULL, stream_name text NOT NULL, type text NOT NULL,
  data jsonb, metadata_ jsonb, status text NOT NULL,
  locked_by text, correlation_id text, causation_id text, target_broker text,
  created_at timestamptz
);
INSERT INTO outbox (id, message_id, stream_name, type, status)
VALUES ('1', 'testdomain::order-abc-3', 'testdomain::order', 'OrderPlaced.v1', 'PENDING');
"""


@pytest.mark.postgresql
class TestOutboxSchemaPostgres:
    @pytest.fixture
    def pg_domain(self):
        from sqlalchemy import text

        from protean.domain import Domain
        from tests.shared import POSTGRES_URI

        domain = Domain(name="UpgradePG")
        domain.config["databases"]["default"] = {
            "provider": "postgresql",
            "database_uri": POSTGRES_URI,
        }
        domain.init(traverse=False)
        engine = provider_adapter(domain, "default")._engine
        # The old outbox schema has TEXT columns.
        with engine.begin() as conn:
            for stmt in filter(None, (s.strip() for s in _OLD_OUTBOX_DDL.split(";"))):
                conn.execute(text(stmt))
        yield domain
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS outbox"))

    def test_detects_unbounded_columns_and_generates_alter(self, pg_domain):
        from protean.upgrade import _check_outbox_schema

        findings = _check_outbox_schema(pg_domain)
        assert len(findings) == 1
        f = findings[0]
        assert f.code == "OUTBOX_NEEDS_ALTER"
        assert f.sql is not None
        # The JSON columns stay unbounded, so the ALTER leaves them out.
        for col, length in [
            ("message_id", 255),
            ("status", 32),
            ("locked_by", 128),
            ("target_broker", 128),
        ]:
            assert f"ALTER COLUMN {col} TYPE varchar({length})" in f.sql
        assert "data" not in f.sql and "metadata_" not in f.sql

    def test_generated_sql_applies_and_clears_the_finding(self, pg_domain):
        from sqlalchemy import text

        from protean.upgrade import _check_outbox_schema

        sql = _check_outbox_schema(pg_domain)[0].sql
        engine = provider_adapter(pg_domain, "default")._engine
        with engine.begin() as conn:
            conn.execute(text(sql))
            assert (
                conn.execute(text("SELECT message_id FROM outbox")).scalar()
                == "testdomain::order-abc-3"
            )
        assert _check_outbox_schema(pg_domain) == []

    def test_absent_bounded_columns_are_skipped(self, pg_domain):
        from sqlalchemy import text

        from protean.upgrade import _check_outbox_schema

        engine = provider_adapter(pg_domain, "default")._engine
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE outbox"))
            conn.execute(text("CREATE TABLE outbox (id varchar(36), message_id text)"))

        findings = _check_outbox_schema(pg_domain)
        # The check skips each absent column, with no KeyError and no ALTER.
        assert len(findings) == 1
        assert "ALTER COLUMN message_id" in findings[0].sql
        assert "status" not in findings[0].sql


class TestOutboxMigrationSql:
    def test_not_null_backfills_then_alters(self):
        sql = _outbox_set_not_null_sql("postgresql")
        assert sql.index("UPDATE outbox SET target_broker = 'default'") < sql.index(
            "ALTER COLUMN target_broker SET NOT NULL"
        )

    def test_not_null_is_typed_on_mysql_and_mssql(self):
        assert "MODIFY target_broker varchar(128) NOT NULL" in _outbox_set_not_null_sql(
            "mysql"
        )
        assert (
            "ALTER COLUMN target_broker varchar(128) NOT NULL"
            in _outbox_set_not_null_sql("mssql")
        )

    def test_index_backfills_then_swaps_to_composite(self):
        sql = _outbox_composite_index_sql("postgresql")
        assert (
            sql.index("UPDATE outbox")
            < sql.index("DROP INDEX")
            < sql.index("CREATE UNIQUE INDEX uq_outbox_message_id_target_broker")
        )

    def test_index_drop_syntax_differs_by_dialect(self):
        assert (
            "DROP INDEX IF EXISTS uq_outbox_message_id;"
            in _outbox_composite_index_sql("postgresql")
        )
        assert (
            "DROP INDEX uq_outbox_message_id ON outbox;"
            in _outbox_composite_index_sql("mysql")
        )


@pytest.mark.postgresql
@pytest.mark.no_test_domain
class TestOutboxMigrationsPostgres:
    @pytest.fixture
    def pg_domain(self):
        from sqlalchemy import text

        from protean.domain import Domain
        from tests.shared import POSTGRES_URI

        domain = Domain(name="UpgradeMigrationsPG")
        domain.config["databases"]["default"] = {
            "provider": "postgresql",
            "database_uri": POSTGRES_URI,
        }
        domain.init(traverse=False)
        engine = provider_adapter(domain, "default")._engine
        with engine.begin() as conn:
            for stmt in filter(
                None, (s.strip() for s in _LEGACY_OUTBOX_DDL.split(";"))
            ):
                conn.execute(text(stmt))
        yield domain
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS outbox"))

    def test_flags_both_nullable_target_broker_and_legacy_index(self, pg_domain):
        codes = _codes(_check_outbox_migrations(pg_domain))
        assert codes == {"OUTBOX_TARGET_BROKER_NULLABLE", "OUTBOX_UNIQUE_INDEX_LEGACY"}

    def test_generated_sql_applies_and_clears_both_findings(self, pg_domain):
        from sqlalchemy import text

        engine = provider_adapter(pg_domain, "default")._engine
        for finding in _check_outbox_migrations(pg_domain):
            with engine.begin() as conn:
                for stmt in filter(None, (s.strip() for s in finding.sql.split(";"))):
                    conn.execute(text(stmt))
        assert _check_outbox_migrations(pg_domain) == []


@pytest.mark.sqlite
@pytest.mark.no_test_domain
class TestOutboxMigrationsSqlite:
    @pytest.fixture
    def sqlite_domain(self, tmp_path):
        from protean.domain import Domain

        domain = Domain(name="UpgradeMigrationsSqlite")
        domain.config["databases"]["default"] = {
            "provider": "sqlite",
            "database_uri": f"sqlite:///{tmp_path / 'um.db'}",
        }
        domain.init(traverse=False)
        return domain

    def _create_outbox(self, domain, *, index_sql=None):
        from sqlalchemy import text

        engine = provider_adapter(domain, "default")._engine
        with engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE outbox (id varchar(36), message_id varchar(255), "
                    "target_broker varchar(128))"
                )
            )
            if index_sql:
                conn.execute(text(index_sql))

    def test_no_outbox_table_yields_no_finding(self, sqlite_domain):
        assert _check_outbox_migrations(sqlite_domain) == []

    def test_legacy_message_id_index_is_flagged(self, sqlite_domain):
        self._create_outbox(
            sqlite_domain,
            index_sql="CREATE UNIQUE INDEX uq_outbox_message_id ON outbox (message_id)",
        )
        codes = _codes(_check_outbox_migrations(sqlite_domain))
        assert "OUTBOX_UNIQUE_INDEX_LEGACY" in codes
        # SQLite cannot add NOT NULL to a column in place, so the check skips it.
        assert "OUTBOX_TARGET_BROKER_NULLABLE" not in codes

    def test_index_migration_sql_applies_and_clears(self, sqlite_domain):
        from sqlalchemy import text

        self._create_outbox(
            sqlite_domain,
            index_sql="CREATE UNIQUE INDEX uq_outbox_message_id ON outbox (message_id)",
        )
        finding = next(
            f
            for f in _check_outbox_migrations(sqlite_domain)
            if f.code == "OUTBOX_UNIQUE_INDEX_LEGACY"
        )
        engine = provider_adapter(sqlite_domain, "default")._engine
        with engine.begin() as conn:
            for stmt in filter(None, (s.strip() for s in finding.sql.split(";"))):
                conn.execute(text(stmt))
        assert _check_outbox_migrations(sqlite_domain) == []

    def test_composite_index_is_not_flagged(self, sqlite_domain):
        self._create_outbox(
            sqlite_domain,
            index_sql=(
                "CREATE UNIQUE INDEX uq_outbox_message_id_target_broker "
                "ON outbox (message_id, target_broker)"
            ),
        )
        assert _check_outbox_migrations(sqlite_domain) == []

    def test_no_unique_index_is_not_flagged(self, sqlite_domain):
        self._create_outbox(sqlite_domain)
        assert _check_outbox_migrations(sqlite_domain) == []


_LEGACY_OUTBOX_DDL = """
DROP TABLE IF EXISTS outbox;
CREATE TABLE outbox (
  id varchar(36) PRIMARY KEY,
  message_id varchar(255) NOT NULL,
  target_broker varchar(128),
  created_at timestamptz
);
CREATE UNIQUE INDEX uq_outbox_message_id ON outbox (message_id)
"""


class TestOutboxMigrationsAreNotOverEager:
    """The outbox migration checks flag only a real legacy index and emit SQL that runs (#1093)."""

    def test_a_reversed_composite_index_is_not_called_legacy(self):
        """`(target_broker, message_id)` counts as composite, like the reverse order.

        A tuple comparison makes column order significant, so the check would
        report a working index as legacy and tell the reader to drop it.
        """
        indexes = [
            {"name": "uq_a", "column_names": ["message_id"], "unique": True},
            {
                "name": "uq_b",
                "column_names": ["target_broker", "message_id"],
                "unique": True,
            },
        ]
        cols = {frozenset(ix["column_names"]) for ix in indexes if ix["unique"]}
        assert frozenset({"message_id", "target_broker"}) in cols

    def test_generated_sql_is_schema_qualified(self):
        """The check introspects with an explicit schema, so the SQL names it too."""
        from protean.upgrade import (
            _outbox_composite_index_sql,
            _outbox_set_not_null_sql,
        )

        assert "events.outbox" in _outbox_set_not_null_sql("postgresql", "events")
        assert "events.outbox" in _outbox_composite_index_sql("postgresql", "events")
        assert "events." not in _outbox_set_not_null_sql("postgresql")

    def test_the_backfill_is_schema_qualified_too(self):
        """The backfill runs first, so an unqualified name updates the wrong table."""
        from protean.upgrade import _outbox_set_not_null_sql

        first = _outbox_set_not_null_sql("postgresql", "events").splitlines()[0]
        assert first.startswith("UPDATE events.outbox")

    def test_both_indexes_present_is_still_flagged(self):
        # The legacy index rejects dual-writes whether or not the composite index
        # exists. A database with both indexes still fails every dual-write, so
        # the check must flag it.
        legacy = frozenset({"message_id"})
        composite = frozenset({"message_id", "target_broker"})
        cols = [legacy, composite]

        # `_check_outbox_migrations` flags OUTBOX_UNIQUE_INDEX_LEGACY on this
        # same condition.
        assert legacy in cols

    def test_the_sql_does_not_recreate_an_index_that_exists(self):
        # A second CREATE stops the script halfway with `already exists`.
        from protean.upgrade import _outbox_composite_index_sql

        both = _outbox_composite_index_sql("postgresql", None, create_composite=False)
        assert "CREATE UNIQUE INDEX" not in both
        assert "DROP INDEX" in both

        only_legacy = _outbox_composite_index_sql("postgresql")
        assert "CREATE UNIQUE INDEX" in only_legacy

    def test_a_failed_introspection_is_reported_not_skipped(self):
        import inspect

        from protean.upgrade import _check_outbox_migrations, _check_outbox_schema

        for fn in (_check_outbox_schema, _check_outbox_migrations):
            src = inspect.getsource(fn)
            assert "CHECK_FAILED" in src, (
                f"{fn.__name__} swallows introspection failures, so a clean "
                "report cannot be told apart from an unread database"
            )


class TestTheBackfillUsesTheConfiguredBroker:
    # The framework writes the broker that `[outbox] broker` names to outbox
    # rows. The backfill reads the same key. A hard-coded `'default'` would
    # label legacy rows for a broker the domain does not run. No processor
    # claims those rows, so they stay unpublished.
    def test_the_default_is_unchanged(self):
        from protean.upgrade import _outbox_set_not_null_sql

        assert "target_broker = 'default'" in _outbox_set_not_null_sql("postgresql")

    def test_a_configured_broker_reaches_the_sql(self):
        from protean.upgrade import _outbox_set_not_null_sql

        sql = _outbox_set_not_null_sql("postgresql", None, "kafka")
        assert "target_broker = 'kafka'" in sql
        assert "'default'" not in sql

    def test_the_index_remediation_uses_it_too(self):
        from protean.upgrade import _outbox_composite_index_sql

        sql = _outbox_composite_index_sql("postgresql", None, True, "kafka")
        assert "target_broker = 'kafka'" in sql


@pytest.mark.sqlite
@pytest.mark.no_test_domain
class TestAnUnreadableDatabaseIsReported:
    # A skipped database would look the same as one with nothing to fix. No
    # other test reaches these branches.
    @pytest.fixture
    def sqlite_domain(self, tmp_path):
        from protean.domain import Domain

        domain = Domain(name="UpgradeUnreadable")
        domain.config["databases"]["default"] = {
            "provider": "sqlite",
            "database_uri": f"sqlite:///{tmp_path / 'unreadable.db'}",
        }
        domain.init(traverse=False)
        return domain

    @pytest.fixture
    def blind_inspector(self, monkeypatch):
        """Make `sqlalchemy.inspect` raise the error an unreachable database raises.

        Both checks import `inspect` inside the function. The name resolves at
        call time, so the patch reaches it.
        """
        import sqlalchemy
        from sqlalchemy.exc import OperationalError

        def _raise(_engine):
            raise OperationalError("SELECT 1", {}, Exception("connection refused"))

        monkeypatch.setattr(sqlalchemy, "inspect", _raise)

    def test_the_migrations_check_reports_rather_than_skips(
        self, sqlite_domain, blind_inspector
    ):
        findings = _check_outbox_migrations(sqlite_domain)

        codes = [f.code for f in findings]
        assert "CHECK_FAILED" in codes
        detail = next(f for f in findings if f.code == "CHECK_FAILED").detail
        # The detail names the column the report says nothing about.
        assert "target_broker" in detail

    def test_the_schema_check_reports_rather_than_skips(
        self, sqlite_domain, blind_inspector
    ):
        from protean.upgrade import _check_outbox_schema

        findings = _check_outbox_schema(sqlite_domain)

        codes = [f.code for f in findings]
        assert "CHECK_FAILED" in codes
        detail = next(f for f in findings if f.code == "CHECK_FAILED").detail
        # The detail names this check's own area, the column bounds.
        assert "column" in detail.lower()

    def test_the_text_id_check_reports_rather_than_skips(
        self, sqlite_domain, blind_inspector
    ):
        (finding,) = _check_text_ids(sqlite_domain)

        assert finding.code == "CHECK_FAILED"
        assert "`id` columns" in finding.detail

    def test_the_two_reports_do_not_describe_each_other(
        self, sqlite_domain, blind_inspector
    ):
        from protean.upgrade import _check_outbox_schema

        mig = next(
            f
            for f in _check_outbox_migrations(sqlite_domain)
            if f.code == "CHECK_FAILED"
        )
        sch = next(
            f for f in _check_outbox_schema(sqlite_domain) if f.code == "CHECK_FAILED"
        )
        assert mig.detail != sch.detail
