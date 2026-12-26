"""Upgrade-readiness checks for moving a domain to a newer Protean release."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from protean.upgrade_uow import scan_domain_source
from protean.utils.outbox import DEFAULT_TARGET_BROKER, Outbox

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine, Inspector
    from sqlalchemy.engine.interfaces import ReflectedColumn, ReflectedIndex

    from protean.domain import Domain


@dataclass
class UpgradeFinding:
    """A change the operator may need to make before upgrading, and how to make it."""

    code: str
    # Either "warning" or "info". A warning makes ``protean upgrade --check`` exit with 1,
    # except a behaviour finding on a field the rewrite changes.
    level: str
    title: str
    detail: str
    remediation: str
    element: str | None = None
    # Generated migration SQL, when the finding has one.
    sql: str | None = None

    def as_dict(self) -> dict[str, str | None]:
        """Return the finding as a dict of its fields."""
        return {
            "code": self.code,
            "level": self.level,
            "title": self.title,
            "detail": self.detail,
            "remediation": self.remediation,
            "element": self.element,
            "sql": self.sql,
        }


def _databases(domain: Domain) -> dict[str, dict[str, Any]]:
    cfg = domain.config.get("databases", {})
    return {k: v for k, v in cfg.items() if isinstance(v, dict)}


def _check_pool_defaults(domain: Domain) -> list[UpgradeFinding]:
    """Warn when a SQL database relies on the raised default pool size."""
    findings: list[UpgradeFinding] = []
    for name, cfg in _databases(domain).items():
        if cfg.get("provider") in ("postgresql", "mssql") and "pool_size" not in cfg:
            findings.append(
                UpgradeFinding(
                    code="POOL_DEFAULTS_CHANGED",
                    level="warning",
                    title=(
                        f"Database `{name}` uses the new default connection-pool size"
                    ),
                    detail=(
                        "0.16 raised the SQLAlchemy pool defaults to pool_size=5, "
                        "max_overflow=10 (from 2/5). With pool settings unset, each "
                        "worker may open up to 15 connections (was 7)."
                    ),
                    remediation=(
                        "Verify the database's max_connections has headroom "
                        f"(workers x 15). To keep the previous behavior, set "
                        f"pool_size=2 and max_overflow=5 on [databases.{name}]."
                    ),
                    element=f"databases.{name}",
                )
            )
    return findings


def _check_elasticsearch_server(domain: Domain) -> list[UpgradeFinding]:
    """Warn that the Elasticsearch provider now defaults to the v8 client."""
    findings: list[UpgradeFinding] = []
    for name, cfg in _databases(domain).items():
        if cfg.get("provider") == "elasticsearch":
            findings.append(
                UpgradeFinding(
                    code="ELASTICSEARCH_SERVER_V8",
                    level="warning",
                    title=(
                        f"Elasticsearch provider `{name}` now defaults to the v8 client"
                    ),
                    detail=(
                        "0.16 installs resolve to the Elasticsearch 8.x client, which "
                        "only connects to an Elasticsearch 8.x server."
                    ),
                    remediation=(
                        "Upgrade the Elasticsearch server to 8.x, or pin "
                        "`elasticsearch<8` to keep the 7.17 client (which connects to "
                        "both 7.x and 8.x servers)."
                    ),
                    element=f"databases.{name}",
                )
            )
    return findings


def _check_health_port(domain: Domain) -> list[UpgradeFinding]:
    """Note the new default health-check port binding for ``protean server``."""
    server_cfg = domain.config.get("server", {})
    health = server_cfg.get("health", {}) if isinstance(server_cfg, dict) else {}
    if isinstance(health, dict) and health.get("enabled") is False:
        return []
    return [
        UpgradeFinding(
            code="HEALTH_PORT_BIND",
            # The merged config defaults always hold a host, so the check cannot
            # tell which users rely on the old default host. The finding fires for
            # every engine. A warning would make `upgrade --check` exit with 1, so the
            # finding stays at "info".
            level="info",
            title="`protean server` health-check server now binds loopback by default",
            detail=(
                "0.16 starts a health-check HTTP server on port 8080 by default "
                "(/healthz, /livez, /readyz). 0.17 changes its default bind host "
                "from 0.0.0.0 to 127.0.0.1, so probes are no longer reachable "
                "off-host unless you opt back in."
            ),
            remediation=(
                "For off-host probes (a load balancer or out-of-pod checker), set "
                '[server.health] host = "0.0.0.0". To run several engines on one '
                "host, give each a distinct port or set port_auto_increment = true. "
                "Set enabled = false to turn the server off."
            ),
            element="server.health",
        )
    ]


def _outbox_string_bounds() -> dict[str, int]:
    """Return the length of each bounded outbox column except ``id``.

    :func:`_check_text_ids` covers ``id``, which can need more than a new length.
    """
    bounds: dict[str, int] = {}
    for fname, field_info in Outbox.model_fields.items():
        if fname == "id":
            continue
        # Pydantic keeps a ``Field(max_length=N)`` bound as a ``MaxLen`` entry in
        # the field's metadata.
        for meta in getattr(field_info, "metadata", []):
            max_length = getattr(meta, "max_length", None)
            if max_length is not None:
                bounds[fname] = max_length
                break
    return bounds


def _alter_statement(dialect: str, column: str, length: int, nullable: bool) -> str:
    if dialect == "postgresql":
        return f"  ALTER COLUMN {column} TYPE varchar({length})"
    if dialect == "mysql":
        null_sql = "NULL" if nullable else "NOT NULL"
        return f"  MODIFY {column} varchar({length}) {null_sql}"
    if dialect in ("mssql", "mssql+pyodbc"):
        null_sql = "NULL" if nullable else "NOT NULL"
        return f"ALTER TABLE outbox ALTER COLUMN {column} varchar({length}) {null_sql};"
    return f"  ALTER COLUMN {column} TYPE varchar({length})"


def _check_outbox_schema(domain: Domain) -> list[UpgradeFinding]:
    """Diff each live outbox table against the bounded Outbox model.

    A string column in a SQL ``outbox`` table needs a migration when it is
    unbounded or wider than the model's bound. Outbox tables created before 0.16
    have unbounded ``TEXT`` columns. The finding carries the backend's ``ALTER``
    that applies the ``VARCHAR(N)`` bounds. An outbox table the check cannot read
    gets a ``CHECK_FAILED`` finding. SQLite enforces no lengths, so a SQLite outbox
    gets no ``ALTER``.
    """
    try:
        from sqlalchemy import inspect as sa_inspect  # noqa: F401, PLC0415
        from sqlalchemy.types import String as SAString  # noqa: F401, PLC0415
    except ImportError:
        return []

    bounds = _outbox_string_bounds()
    findings: list[UpgradeFinding] = []

    for name, engine, schema in _sa_outbox_engines(domain):
        dialect = engine.dialect.name
        try:
            outbox = _read_outbox(engine, schema, with_indexes=False)
        except Exception as exc:  # noqa: BLE001 - reported as a CHECK_FAILED finding
            # ``protean upgrade --check`` documents CHECK_FAILED as "a check could
            # not complete; the report may be incomplete for that area". A silent
            # skip would let a clean report mean two different things.
            findings.append(_bounds_check_failed(name, exc))
            continue
        if outbox is None:
            continue

        if dialect == "sqlite":
            # SQLite does not enforce VARCHAR lengths.
            continue

        columns, _ = outbox
        alters = _bounds_alters(dialect, columns, bounds)
        if not alters:
            continue

        findings.append(_needs_alter_finding(name, dialect, alters))
    return findings


def _sa_outbox_engines(domain: Domain) -> Iterator[tuple[str, Any, str | None]]:
    """Yield each SQLAlchemy provider's name, engine and outbox schema."""
    from protean.adapters.database.sqlalchemy import SADatabase  # noqa: PLC0415

    for name, provider in domain.databases.items():
        adapter = provider._adapter
        if not isinstance(adapter, SADatabase):
            continue
        # Honor a non-default provider schema so the right outbox table is found.
        yield name, adapter._engine, adapter._metadata.schema


def _read_outbox(
    engine: Any, schema: str | None, *, with_indexes: bool
) -> tuple[dict[str, ReflectedColumn], list[ReflectedIndex]] | None:
    """Read the outbox table's columns, and its indexes when asked.

    Returns ``None`` when the database has no outbox table. Lets any inspection
    error propagate, so the caller can report it.
    """
    from sqlalchemy import inspect as sa_inspect  # noqa: PLC0415

    inspector = sa_inspect(engine)
    if not inspector.has_table("outbox", schema=schema):
        return None
    columns = {c["name"]: c for c in inspector.get_columns("outbox", schema=schema)}
    indexes = inspector.get_indexes("outbox", schema=schema) if with_indexes else []
    return columns, indexes


def _bounds_check_failed(name: str, exc: Exception) -> UpgradeFinding:
    return UpgradeFinding(
        code="CHECK_FAILED",
        level="warning",
        title=f"Could not inspect the outbox table on `{name}`",
        detail=(
            f"Reading the schema raised {type(exc).__name__}: {exc}. "
            "The outbox column-bounds check did not run for this "
            "database, so this report says nothing about its column "
            "widths."
        ),
        remediation=(
            "Check the database is reachable and the credentials can read "
            "table metadata, then run `protean upgrade --check` again."
        ),
        element=f"databases.{name}",
    )


def _bounds_alters(
    dialect: str, columns: dict[str, ReflectedColumn], bounds: dict[str, int]
) -> list[str]:
    """Return one ALTER per bounded outbox column that needs narrowing.

    A column needs one when it is not a string type, has no length, or is
    longer than its bound. Columns missing from *columns* are skipped.
    """
    from sqlalchemy.types import String as SAString  # noqa: PLC0415

    alters: list[str] = []
    for column, target_len in bounds.items():
        col = columns.get(column)
        if col is None:
            continue
        col_type = col.get("type")
        current_len = getattr(col_type, "length", None)
        is_string = isinstance(col_type, SAString)
        if (not is_string) or current_len is None or current_len > target_len:
            alters.append(
                _alter_statement(
                    dialect, column, target_len, bool(col.get("nullable", True))
                )
            )
    return alters


def _needs_alter_finding(name: str, dialect: str, alters: list[str]) -> UpgradeFinding:
    if dialect in ("mssql", "mssql+pyodbc"):
        sql = "\n".join(alters)
    else:
        sql = "ALTER TABLE outbox\n" + ",\n".join(alters) + ";"

    return UpgradeFinding(
        code="OUTBOX_NEEDS_ALTER",
        level="warning",
        title=(f"Outbox table on `{name}` still has unbounded string columns"),
        detail=(
            "0.16 bounds the Outbox string columns with VARCHAR(N) to unblock "
            "indexing and reduce storage. The existing table keeps working "
            "as-is; apply the migration below to match the new schema."
        ),
        remediation=(
            "Review the generated SQL, confirm no existing value exceeds the "
            "new bounds, then run it against this database."
        ),
        element=f"databases.{name}",
        sql=sql,
    )


# The tables whose ``id`` 0.19 declares as text.
_TEXT_ID_TABLES = ("outbox", "processed_message")


def _refuses_text_id(
    engine: Engine, inspector: Inspector, table: str, schema: str | None
) -> bool:
    """Return whether the ``id`` column of *table* cannot hold a 36-character string."""
    from sqlalchemy.types import String  # noqa: PLC0415

    if engine.dialect.name == "sqlite":
        return _id_is_sqlite_rowid(engine, inspector, table, schema)
    for column in inspector.get_columns(table, schema=schema):
        if column["name"] == "id":
            col_type = column["type"]
            if not isinstance(col_type, String):
                return True
            return col_type.length is not None and col_type.length < 36
    return False


def _id_is_sqlite_rowid(
    engine: Engine, inspector: Inspector, table: str, schema: str | None
) -> bool:
    """Return whether ``id`` is an alias of the SQLite rowid, which holds integers only."""
    from sqlalchemy import text  # noqa: PLC0415

    key = inspector.get_pk_constraint(table, schema=schema)
    if key["constrained_columns"] != ["id"]:
        return False
    # The declared type does not settle it: ``INT PRIMARY KEY`` and
    # ``INTEGER PRIMARY KEY DESC`` hold text. SQLite builds an index for every
    # primary key except a rowid alias.
    with engine.connect() as connection:
        key_index = connection.execute(
            text(
                "SELECT 1 FROM pragma_index_list(:table, :schema) WHERE origin = 'pk'"
            ),
            {"table": table, "schema": schema or "main"},
        ).first()
    return key_index is None


def _check_text_ids(domain: Domain) -> list[UpgradeFinding]:
    """Flag each outbox and processed-message table that cannot hold a text ``id``.

    A table the check cannot read gets a ``CHECK_FAILED`` finding.
    """
    try:
        from sqlalchemy import inspect as sa_inspect  # noqa: PLC0415
    except ImportError:
        return []

    findings: list[UpgradeFinding] = []
    for name, engine, schema in _sa_outbox_engines(domain):
        try:
            inspector = sa_inspect(engine)
            tables = [
                table
                for table in _TEXT_ID_TABLES
                if inspector.has_table(table, schema=schema)
                and _refuses_text_id(engine, inspector, table, schema)
            ]
        except Exception as exc:  # noqa: BLE001 - reported as a CHECK_FAILED finding
            findings.append(_text_id_check_failed(name, exc))
            continue
        findings += [_text_id_finding(name, table) for table in tables]
    return findings


def _text_id_finding(name: str, table: str) -> UpgradeFinding:
    return UpgradeFinding(
        code="TEXT_ID_NEEDS_CONVERSION",
        level="warning",
        title=f"The `id` column of `{table}` on `{name}` cannot hold a text id",
        detail=(
            f"0.19 writes a 36-character string to `{table}.id`. The column has "
            "another type or is too short, so saving a row fails until you "
            "convert it."
        ),
        remediation=(
            "Stop the server and convert the column with the statements in "
            "https://docs.proteanhq.com/reference/migration/v0-19/"
            "#convert-the-id-columns."
        ),
        element=f"databases.{name}",
    )


def _text_id_check_failed(name: str, exc: Exception) -> UpgradeFinding:
    return UpgradeFinding(
        code="CHECK_FAILED",
        level="warning",
        title=f"Could not inspect the `id` columns on `{name}`",
        detail=(
            f"Reading the schema raised {type(exc).__name__}: {exc}. "
            "The text id check did not run for this database, so this report says "
            "nothing about the `id` columns of `outbox` and `processed_message`."
        ),
        remediation=(
            "Check the database is reachable and the credentials can read "
            "table metadata, then run `protean upgrade --check` again."
        ),
        element=f"databases.{name}",
    )


def _summarise(sites: list[str], limit: int = 10) -> str:
    shown = ", ".join(sorted(sites)[:limit])
    extra = len(sites) - limit
    return f"{shown} (and {extra} more)" if extra > 0 else shown


def _check_unit_of_work_transaction(domain: Domain) -> list[UpgradeFinding]:
    """Report nested Unit of Work blocks and external calls inside a block.

    A Unit of Work runs as one database transaction (ADR-0027). A nested block
    of the same domain joins the outermost transaction and gets no savepoint. An
    inner rollback then rolls back the whole transaction. A nested block of
    another domain raises ``TransactionError``.
    External I/O inside a block holds row locks for the length of the call. The
    user's code did not change. So a diff of that code shows neither risk.
    """
    nested, io_sites, total_blocks = scan_domain_source(domain)
    findings: list[UpgradeFinding] = []

    if nested:
        findings.append(
            UpgradeFinding(
                code="NESTED_UNIT_OF_WORK",
                level="warning",
                title=f"{len(nested)} nested Unit of Work block(s)",
                detail=(
                    "A Unit of Work opened while another of the same domain is "
                    "active now joins the outermost transaction instead of "
                    "running independently (ADR-0027). There are no savepoints, "
                    "so a rollback in the inner block rolls back the outer one "
                    "too. One of another domain raises `TransactionError`. "
                    "Found at: "
                    f"{_summarise(nested)}."
                ),
                remediation=(
                    "Check each site for an inner rollback (an explicit "
                    "`uow.rollback()`, or an exception caught outside the inner "
                    "block) that previously left the outer work intact. If the "
                    "inner block must be able to fail on its own, give it its "
                    "own use case rather than nesting it."
                ),
            )
        )
    elif total_blocks:
        findings.append(
            UpgradeFinding(
                code="UNIT_OF_WORK_NESTING_REVIEW",
                level="info",
                title=f"{total_blocks} Unit of Work block(s) to review for nesting",
                detail=(
                    "No Unit of Work is opened inside another in the same "
                    "function. Nesting through a call, where a handler's Unit of "
                    "Work invokes a service method that opens its own, cannot be "
                    "seen statically, and after ADR-0027 a nested rollback dooms "
                    "the whole transaction."
                ),
                remediation=(
                    "Walk the call graph under these blocks looking for another "
                    "`UnitOfWork()`. Nesting within one domain is safe as long "
                    "as nothing inside relies on rolling back independently. "
                    "Move a Unit of Work of another domain outside the block, "
                    "because starting it inside raises `TransactionError`."
                ),
            )
        )

    if io_sites:
        findings.append(
            UpgradeFinding(
                code="IO_INSIDE_UNIT_OF_WORK",
                level="warning",
                title=f"{len(io_sites)} external call(s) inside a Unit of Work",
                detail=(
                    "A Unit of Work is now one real database transaction "
                    "(ADR-0027), so it holds its row locks and its pooled "
                    "connection for as long as the block runs. Under the "
                    "previous AUTOCOMMIT model no transaction was open, so a "
                    "call out cost only wall-clock time. Found at: "
                    f"{_summarise(io_sites)}."
                ),
                remediation=(
                    "Move the call outside the Unit of Work: commit the domain "
                    "change first and then do the external work, or raise an "
                    "event and let the outbox publish it after the transaction "
                    "commits."
                ),
            )
        )

    return findings


def _backfill_sql(
    schema: str | None = None, broker: str = DEFAULT_TARGET_BROKER
) -> str:
    """Backfill legacy NULL ``target_broker`` rows with the domain's own broker.

    Both outbox migrations start with this backfill. A NULL ``target_broker``
    violates the NOT NULL constraint. A UNIQUE index treats NULLs as distinct. So
    a NULL also defeats the composite idempotency index.

    The framework writes the name configured in ``[outbox] broker``.
    ``'default'`` is only the default value of that setting. A hard-coded
    ``'default'`` would label legacy rows for a broker the domain does not run.
    Its processor would never claim them, and they would stay unpublished.
    """
    return (
        f"UPDATE {_qualified('outbox', schema)} SET target_broker = '{broker}' "
        "WHERE target_broker IS NULL;"
    )


def _qualified(table: str, schema: str | None) -> str:
    """Return ``schema.table`` when *schema* is set, and *table* otherwise.

    The check reads the table in an explicit schema. The generated SQL has to
    reach the same table. An unqualified name resolves against the session's
    search path, which can name a different table, or none.
    """
    return f"{schema}.{table}" if schema else table


def _outbox_set_not_null_sql(
    dialect: str, schema: str | None = None, broker: str = DEFAULT_TARGET_BROKER
) -> str:
    """Return SQL that backfills NULLs and makes ``target_broker`` ``NOT NULL``."""
    table = _qualified("outbox", schema)
    if dialect == "mysql":
        alter = f"ALTER TABLE {table} MODIFY target_broker varchar(128) NOT NULL;"
    elif dialect in ("mssql", "mssql+pyodbc"):
        alter = f"ALTER TABLE {table} ALTER COLUMN target_broker varchar(128) NOT NULL;"
    else:
        alter = f"ALTER TABLE {table} ALTER COLUMN target_broker SET NOT NULL;"
    return f"{_backfill_sql(schema, broker)}\n{alter}"


def _outbox_composite_index_sql(
    dialect: str,
    schema: str | None = None,
    create_composite: bool = True,
    broker: str = DEFAULT_TARGET_BROKER,
) -> str:
    """Return SQL that replaces ``uq_outbox_message_id`` with the composite index.

    *create_composite* is ``False`` when the composite index already exists and
    only the legacy index needs dropping. A ``CREATE`` for an existing index
    would make the script fail halfway.
    """
    table = _qualified("outbox", schema)
    if dialect in ("mysql", "mssql", "mssql+pyodbc"):
        drop = f"DROP INDEX uq_outbox_message_id ON {table};"
    else:
        drop = f"DROP INDEX IF EXISTS {_qualified('uq_outbox_message_id', schema)};"
    statements = [_backfill_sql(schema, broker), drop]
    if create_composite:
        statements.append(
            "CREATE UNIQUE INDEX uq_outbox_message_id_target_broker\n"
            f"  ON {table} (message_id, target_broker);"
        )
    return "\n".join(statements)


def _check_outbox_migrations(domain: Domain) -> list[UpgradeFinding]:
    """Flag the outbox structural changes from 0.16.1 and 0.16.2 on each live table.

    In 0.16.1 the recommended unique index became composite over
    (``message_id``, ``target_broker``). In 0.16.2 ``target_broker`` became
    ``NOT NULL``. Protean never alters a populated table, so an outbox created on
    an earlier 0.16 release keeps the old shape. Each finding carries the SQL that
    brings the table in line. :func:`_check_outbox_schema` covers the column
    length bounds.
    """
    try:
        from sqlalchemy import inspect as sa_inspect  # noqa: F401, PLC0415
    except ImportError:
        return []

    broker = domain.config.get("outbox", {}).get("broker", DEFAULT_TARGET_BROKER)

    findings: list[UpgradeFinding] = []
    for name, engine, schema in _sa_outbox_engines(domain):
        dialect = engine.dialect.name
        try:
            outbox = _read_outbox(engine, schema, with_indexes=True)
        except Exception as exc:  # noqa: BLE001 - reported as a CHECK_FAILED finding
            # ``protean upgrade --check`` documents CHECK_FAILED as "a check could
            # not complete; the report may be incomplete for that area". With a
            # silent skip, a clean report could mean "your schema is current" or
            # "the check could not read it". The reader could not tell which.
            findings.append(_migrations_check_failed(name, exc))
            continue
        if outbox is None:
            continue

        columns, indexes = outbox
        nullable = _target_broker_nullable_finding(
            name, dialect, schema, broker, columns
        )
        if nullable is not None:
            findings.append(nullable)
        legacy = _legacy_unique_index_finding(name, dialect, schema, broker, indexes)
        if legacy is not None:
            findings.append(legacy)

    return findings


def _migrations_check_failed(name: str, exc: Exception) -> UpgradeFinding:
    return UpgradeFinding(
        code="CHECK_FAILED",
        level="warning",
        title=f"Could not inspect the outbox table on `{name}`",
        detail=(
            f"Reading the schema raised {type(exc).__name__}: {exc}. "
            "The outbox migration checks did not run for this "
            "database, so this report says nothing about its "
            "`target_broker` column or its unique index."
        ),
        remediation=(
            "Check the database is reachable and the credentials can "
            "read table metadata, then run `protean upgrade --check` "
            "again."
        ),
        element=f"databases.{name}",
    )


def _target_broker_nullable_finding(
    name: str,
    dialect: str,
    schema: str | None,
    broker: str,
    columns: dict[str, ReflectedColumn],
) -> UpgradeFinding | None:
    # SQLite cannot add NOT NULL in place and needs a full table rebuild, which
    # the migration guide covers. Only the other backends get generated SQL.
    target_broker = columns.get("target_broker")
    if (
        target_broker is not None
        and target_broker.get("nullable", True)
        and dialect != "sqlite"
    ):
        return UpgradeFinding(
            code="OUTBOX_TARGET_BROKER_NULLABLE",
            level="warning",
            title=f"Outbox `target_broker` on `{name}` is still nullable",
            detail=(
                "0.16.2 makes `Outbox.target_broker` NOT NULL. A NULL row "
                "bypasses the (message_id, target_broker) idempotency index "
                "(NULLs compare as distinct), silently reopening the "
                "duplicate-publish window. From 0.19, loading a NULL row raises "
                "`ValidationError`, so backfill before you start the upgraded "
                "server."
            ),
            remediation=(
                "Review the generated SQL, then run it. The backfill uses "
                "this domain's configured internal broker."
            ),
            element=f"databases.{name}",
            sql=_outbox_set_not_null_sql(dialect, schema, broker),
        )
    return None


def _legacy_unique_index_finding(
    name: str,
    dialect: str,
    schema: str | None,
    broker: str,
    indexes: list[ReflectedIndex],
) -> UpgradeFinding | None:
    # Protean recommends the composite index and does not create it, so a
    # database with neither index has nothing to fix. An index over
    # (target_broker, message_id) serves idempotency as well as one over
    # (message_id, target_broker). So the check compares column sets. A finding
    # on that index would tell the operator to drop a working index.
    unique_index_cols = [
        frozenset(ix.get("column_names") or []) for ix in indexes if ix.get("unique")
    ]
    # A unique index on `message_id` alone rejects the second dual-write row,
    # whatever other indexes exist. So the check flags the legacy index even
    # when the composite index is present.
    has_legacy = frozenset({"message_id"}) in unique_index_cols
    has_composite = frozenset({"message_id", "target_broker"}) in unique_index_cols
    if has_legacy:
        return UpgradeFinding(
            code="OUTBOX_UNIQUE_INDEX_LEGACY",
            level="warning",
            title=f"Outbox unique index on `{name}` is `message_id`-only",
            detail=(
                "0.16.1 changed the recommended outbox unique index from "
                "`message_id` alone to a composite over (message_id, "
                "target_broker). A single event is dual-written once per "
                "target broker (all rows sharing one message_id), so the "
                "single-column index rejects the framework's own dual-write "
                "with a UniqueViolation."
            ),
            remediation=(
                "Review the generated SQL, then run it. The backfill uses "
                "this domain's configured internal broker."
            ),
            element=f"databases.{name}",
            sql=_outbox_composite_index_sql(
                dialect,
                schema,
                create_composite=not has_composite,
                broker=broker,
            ),
        )
    return None


# ``run_upgrade_checks`` reports findings in the order of this tuple.
_CHECKS: tuple[Callable[[Domain], list[UpgradeFinding]], ...] = (
    _check_pool_defaults,
    _check_elasticsearch_server,
    _check_health_port,
    _check_outbox_schema,
    _check_text_ids,
    _check_outbox_migrations,
    _check_unit_of_work_transaction,
)


def run_upgrade_checks(domain: Domain) -> list[UpgradeFinding]:
    """Run every upgrade-readiness check against an initialized domain.

    Each check only reads the loaded domain and, when a database connection is
    available, its schema. A schema finding carries SQL for the operator to review
    and run. Migrations belong to the adapter and the operator, so no check applies
    the SQL. When a check raises, the other checks still run. The report then holds
    a ``CHECK_FAILED`` warning for the failed check.

    Returns:
        The findings of all checks, in report order.
    """
    findings: list[UpgradeFinding] = []
    for check in _CHECKS:
        try:
            findings.extend(check(domain))
        except Exception as exc:  # noqa: BLE001 - one failing check must not stop the report
            findings.append(
                UpgradeFinding(
                    code="CHECK_FAILED",
                    level="warning",
                    title=f"Upgrade check `{check.__name__}` did not complete",
                    detail=(
                        f"The check raised {type(exc).__name__}: {exc}. The report "
                        "may be incomplete for this area."
                    ),
                    remediation=(
                        "Re-run with the database reachable and the domain fully "
                        "configured; report the error if it persists."
                    ),
                )
            )
    return findings
