"""Run the ``protean db`` migration commands on a domain written to a folder.

A test writes or copies ``domain.py`` into a folder, runs a command through Typer's
``CliRunner``, rewrites the model, and runs the next command. Each command loads
the domain from the file again, so it sees the rewritten model. Each loaded
domain is closed after the command, so no connection stays open to the test's
database.

The fresh-database helpers create a database of its own for one test on a
shared server and drop it afterwards.
"""

from __future__ import annotations

import contextlib
import json
import re
import shutil
import sys
import textwrap
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import sqlalchemy
from click.testing import Result
from sqlalchemy.engine import make_url
from typer.testing import CliRunner

from protean.cli import app
from protean.utils.domain_discovery import derive_domain

runner = CliRunner()

MIGRATOR_MODULE = "protean.adapters.database.schema_migrator.alembic_migrator"


class _AlembicNotInstalled:
    """A meta path finder that fails ``import alembic`` as an install without it does."""

    def find_spec(self, fullname: str, path: Any = None, target: Any = None) -> None:
        if fullname == "alembic" or fullname.startswith("alembic."):
            raise ModuleNotFoundError("No module named 'alembic'", name="alembic")


def block_alembic(monkeypatch: Any) -> None:
    """Make ``import alembic`` fail for the rest of the test."""
    for name in [n for n in sys.modules if n == "alembic" or n.startswith("alembic.")]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.delitem(sys.modules, MIGRATOR_MODULE, raising=False)
    monkeypatch.setattr(sys, "meta_path", [_AlembicNotInstalled(), *sys.meta_path])


DOMAIN_HEADER = """
from datetime import datetime
from typing import Any

from protean import Aggregate, DatabaseModel, Domain, Index
from protean.fields import auto, field
from protean.utils.query import Q

domain = Domain(name="Shop")
domain.config["identity_type"] = {identity_type!r}
domain.config["databases"].update({databases!r})
"""

MODELS = Path(__file__).parent / "migration_models"

# The model the add-field flow starts from.
PRODUCT = (MODELS / "product.py").read_text(encoding="utf-8")

PRODUCT_WITH_PRICE = (MODELS / "product_with_price.py").read_text(encoding="utf-8")


# A ``Product`` whose ``sku`` is plain, then unique, then joined by a unique
# ``code``.
PRODUCT_WITH_SKU = (MODELS / "product_with_sku.py").read_text(encoding="utf-8")

PRODUCT_WITH_UNIQUE_SKU = (MODELS / "product_with_unique_sku.py").read_text(
    encoding="utf-8"
)

PRODUCT_WITH_UNIQUE_CODE = (MODELS / "product_with_unique_code.py").read_text(
    encoding="utf-8"
)

PRODUCT_WITH_UNIQUE_SKU_AND_CODE = (
    MODELS / "product_with_unique_sku_and_code.py"
).read_text(encoding="utf-8")

PRODUCT_WITH_UNIQUE_SKU_AND_PRICE = (
    MODELS / "product_with_unique_sku_and_price.py"
).read_text(encoding="utf-8")

PRODUCT_WITH_UNIQUE_SKU_AND_DESC_INDEX = (
    MODELS / "product_with_unique_sku_and_desc_index.py"
).read_text(encoding="utf-8")

# The ``product`` table of ``PRODUCT_WITH_PRICE``, as source for a migration.
PRODUCT_TABLE_WITH_PRICE = (
    "sa.Table('product', sa.MetaData(), "
    "sa.Column('name', sa.String(length=50)), "
    "sa.Column('price', sa.Integer()), "
    "sa.Column('id', sa.String(length=36), nullable=False), "
    "sa.Column('_version', sa.Integer()), "
    "sa.PrimaryKeyConstraint('id'), sa.UniqueConstraint('id'))"
)

PRODUCT_TABLE_WITH_SKU = PRODUCT_TABLE_WITH_PRICE.replace(
    "sa.Column('price', sa.Integer())", "sa.Column('sku', sa.String(length=20))"
)

# A ``Product`` whose ``phone`` value object is plain, then unique.
PRODUCT_WITH_PHONE = (MODELS / "product_with_phone.py").read_text(encoding="utf-8")

PRODUCT_WITH_UNIQUE_PHONE = (MODELS / "product_with_unique_phone.py").read_text(
    encoding="utf-8"
)

# ``product_<field>_key`` for this field is 64 characters long: one over
# PostgreSQL's limit, and exactly MySQL's.
LONG_UNIQUE_FIELD = "stock_keeping_unit_code_long_enough_to_fill_the_name"

PRODUCT_WITH_LONG_UNIQUE_FIELD = (
    MODELS / "product_with_long_unique_field.py"
).read_text(encoding="utf-8")


def no_change_model(dialect: str) -> str:
    """Return a model with each index kind ``dialect`` supports and custom column types."""
    indexes = [
        'Index("name")',
        'Index("sku", unique=True)',
        'Index("name", "price", name="ix_product_name_price")',
        'Index("price", desc=["price"], name="ix_product_price_desc")',
    ]
    if dialect in ("sqlite", "postgresql"):
        indexes.append('Index("name", where=Q(price__gt=0), name="ix_product_paid")')
    if dialect in ("postgresql", "mssql"):
        indexes.append(
            'Index("sku", include=["price"], name="ix_product_sku_covering")'
        )
    return f"""
class Product(Aggregate, indexes=[{", ".join(indexes)}]):
    name: str | None = field(max_length=50, default=None)
    sku: str | None = field(max_length=20, unique=True, default=None)
    price: int | None = None
    tags: list[Any] = field(default_factory=list)
    extra: dict[str, Any] | list[Any] = field(default_factory=dict)
    released_at: datetime | None = None


class Counter(Aggregate):
    id: str = auto(identifier=True)
    label: str | None = field(max_length=20, default=None)
"""


# A raw index on ``product.name`` per dialect, an expression index where the
# database has them.
RAW_NAME_INDEX = {
    "sqlite": "CREATE INDEX ix_product_raw ON product (lower(name))",
    "postgresql": "CREATE INDEX ix_product_raw ON product (lower(name))",
    "mysql": "CREATE INDEX ix_product_raw ON product ((lower(name)))",
    "mariadb": "CREATE INDEX ix_product_raw ON product (name(10))",
    "mssql": "CREATE INDEX ix_product_raw ON product (name) WITH (FILLFACTOR = 80)",
}

RAW_PRICE_INDEX = "CREATE INDEX ix_product_raw_price ON product (price)"

OTHER_DIALECT_INDEX = "CREATE INDEX ix_product_other ON product (name)"


def raw_index_model(dialect: str, with_price_index: bool = False) -> str:
    """Return a ``Product`` whose database model holds raw indexes for ``dialect`` and for another dialect."""
    other = "sqlite" if dialect != "sqlite" else "postgresql"
    indexes = [
        f'Index.from_sql("{dialect}", "{RAW_NAME_INDEX[dialect]}", name="ix_product_raw")',
        f'Index.from_sql("{other}", "{OTHER_DIALECT_INDEX}", name="ix_product_other")',
    ]
    if with_price_index:
        indexes.append(
            f'Index.from_sql("{dialect}", "{RAW_PRICE_INDEX}", name="ix_product_raw_price")'
        )
    return f"""
class Product(Aggregate):
    name: str | None = field(max_length=50, default=None)
    price: int | None = None


class ProductModel(DatabaseModel, part_of=Product, indexes=[{", ".join(indexes)}]):
    pass
"""


def index_names(url: str, table: str) -> set[str]:
    """Return the names of the indexes on ``table``, read from the database catalog.

    SQLAlchemy skips expression indexes when it reflects a SQLite table, so the
    function reads SQLite from ``sqlite_master``.
    """
    engine = sqlalchemy.create_engine(url)
    try:
        with engine.connect() as connection:
            if engine.dialect.name == "sqlite":
                rows = connection.execute(
                    sqlalchemy.text(
                        "SELECT name FROM sqlite_master "
                        "WHERE type = 'index' AND tbl_name = :t"
                    ),
                    {"t": table},
                )
                return {row[0] for row in rows}
            return {
                index["name"]
                for index in sqlalchemy.inspect(connection).get_indexes(table)
                if index["name"]
            }
    finally:
        engine.dispose()


def assert_raw_indexes_migrate(
    project: MigrationsProject, url: str, dialect: str
) -> None:
    """Run the raw-index flow and check each step against the database.

    The initial migration creates the raw index for ``dialect`` and not the
    one for another dialect. A second ``migrate`` finds no change. A raw index
    added to the model gets a migration of its own, and its downgrade drops it.
    """
    project.write(raw_index_model(dialect))
    project.run_ok("init")
    project.run_ok("migrate", "-m", "initial")
    project.run_ok("upgrade")
    names = index_names(url, "product")
    assert "ix_product_raw" in names
    assert "ix_product_other" not in names

    result = project.run_ok("migrate", "-m", "nothing")
    assert "No changes detected; no migration written." in result.output

    project.write(raw_index_model(dialect, with_price_index=True))
    result = project.run_ok("migrate", "-m", "price index")
    assert "Wrote migration" in result.output
    project.run_ok("upgrade")
    assert {"ix_product_raw", "ix_product_raw_price"} <= index_names(url, "product")

    project.run_ok("downgrade", "-1")
    names = index_names(url, "product")
    assert "ix_product_raw_price" not in names
    assert "ix_product_raw" in names


class MigrationsProject:
    """A folder holding ``domain.py``, where the ``protean db`` commands run.

    The test must run from ``root``, so the default ``migrations`` folder and a
    relative SQLite URL resolve there.
    """

    def __init__(
        self,
        root: Path,
        databases: dict[str, Any],
        identity_type: str = "string",
        event_store: dict[str, Any] | None = None,
    ) -> None:
        self.root = root
        self.databases = databases
        self.identity_type = identity_type
        self.event_store = event_store

    def write(self, model: str) -> None:
        """Write ``domain.py`` with ``model``, the source of its elements."""
        header = DOMAIN_HEADER.format(
            identity_type=self.identity_type, databases=self.databases
        )
        if self.event_store is not None:
            header += f'domain.config["event_store"] = {self.event_store!r}\n'
        (self.root / "domain.py").write_text(
            textwrap.dedent(header) + textwrap.dedent(model), encoding="utf-8"
        )
        self._forget_bytecode()

    def copy_model(self, model: Path) -> None:
        """Copy the domain module ``model`` to ``domain.py``.

        ``model`` binds ``domain`` itself. A ``domain.toml`` beside the copy
        sets the project's identity type, databases and event store.
        """
        config: dict[str, Any] = {
            "identity_type": self.identity_type,
            "databases": self.databases,
        }
        if self.event_store is not None:
            config["event_store"] = self.event_store
        write_domain_toml(self.root, config)
        shutil.copyfile(model, self.root / "domain.py")
        self._forget_bytecode()

    def _forget_bytecode(self) -> None:
        # A rewrite of the same size within the same second matches the cached
        # bytecode's size and timestamp, so the import would load the old model.
        shutil.rmtree(self.root / "__pycache__", ignore_errors=True)

    def run(self, *args: str) -> Result:
        """Run ``protean db <args> --domain domain.py`` and return the result."""
        return self.invoke("db", *args, "--domain", "domain.py")

    def invoke(self, *args: str) -> Result:
        """Run ``protean <args>`` as given and return the result."""
        self.forget_modules()
        try:
            return runner.invoke(app, list(args))
        finally:
            self._close_loaded_domain()
            self.forget_modules()

    def alembic(self, *args: str) -> None:
        """Run ``alembic <args>`` in this process, as Alembic's own CLI does.

        Raises ``AssertionError`` when Alembic rejects the arguments or reports
        a command error.
        """
        import alembic.config  # Alembic is an optional extra.

        self.forget_modules()
        try:
            alembic.config.main(argv=list(args))
        except SystemExit as exc:
            # Alembic's CLI exits on an error, and a SystemExit would end pytest.
            raise AssertionError(f"alembic {list(args)} exited {exc.code}") from exc
        finally:
            self._close_loaded_domain()
            self.forget_modules()

    def run_ok(self, *args: str) -> Result:
        """Run a command and fail the test when it does not exit 0."""
        result = self.run(*args)
        assert result.exit_code == 0, result.output
        return result

    @contextlib.contextmanager
    def domain(self) -> Iterator[Any]:
        """Load and initialize the domain, and yield it inside its context."""
        self.forget_modules()
        domain = derive_domain("domain.py")
        assert domain is not None
        domain.init()
        try:
            with domain.domain_context():
                yield domain
        finally:
            domain.close()
            self.forget_modules()

    def add_products(self, *names: str) -> None:
        """Save one ``Product`` per name through the repository."""
        with self.domain() as domain:
            product_cls = domain.registry.aggregates["domain.Product"].cls
            repository = domain.repository_for(product_cls)
            for name in names:
                repository.add(product_cls(name=name))

    def versions(self) -> list[Path]:
        """Return the files in ``migrations/versions``, sorted by file name."""
        return sorted((self.root / "migrations" / "versions").glob("*.py"))

    def forget_modules(self) -> None:
        """Drop every module imported from ``root``, so the next load reads the files."""
        for name, module in list(sys.modules.items()):
            module_file = getattr(module, "__file__", None) or ""
            if module_file.startswith(str(self.root)):
                del sys.modules[name]

    def _close_loaded_domain(self) -> None:
        module = sys.modules.get("domain")
        loaded = getattr(module, "domain", None)
        if loaded is not None:
            loaded.close()


def write_domain_toml(directory: Path, config: dict[str, Any]) -> None:
    """Write ``config`` to ``directory/domain.toml``, each dict as an inline table.

    Each value is a string, a bool or a dict of those, nested to any depth.
    """
    (directory / "domain.toml").write_text(
        "".join(
            f"{_toml_string(key)} = {_toml_value(value)}\n"
            for key, value in config.items()
        ),
        encoding="utf-8",
    )


def _toml_value(value: Any) -> str:
    """Return ``value`` as a TOML value, a dict as an inline table."""
    if isinstance(value, dict):
        items = (f"{_toml_string(k)} = {_toml_value(v)}" for k, v in value.items())
        return "{" + ", ".join(items) + "}"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return _toml_string(value)
    raise TypeError(f"No TOML form for {value!r}")


def _toml_string(value: str) -> str:
    """Return ``value`` as a TOML basic string, for a key or a value."""
    # JSON escapes the quote, the backslash and U+0000 to U+001F the way a
    # TOML basic string does. ensure_ascii would write a surrogate pair past
    # U+FFFF, which TOML rejects, and JSON leaves DEL bare, which TOML forbids.
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")


def make_project(
    tmp_path: Path,
    monkeypatch: Any,
    databases: dict[str, Any],
    identity_type: str = "string",
) -> MigrationsProject:
    """Return a project in ``tmp_path``, which becomes the working folder for the test.

    ``monkeypatch`` restores the working folder, the environment and
    ``sys.path`` afterwards.
    """
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PROTEAN_DOMAIN", raising=False)
    # With DOMAIN_ROOT_PATH set, Domain() reads its config from that folder and
    # ignores the domain.toml that copy_model writes.
    monkeypatch.delenv("DOMAIN_ROOT_PATH", raising=False)
    monkeypatch.setenv("PROTEAN_NO_AUTO_LOGGING", "1")
    monkeypatch.setattr(sys, "path", sys.path[:])
    return MigrationsProject(tmp_path, databases, identity_type)


def migrate_add_field_and_upgrade(project: MigrationsProject) -> None:
    """Run the add-field flow: two rows at head, then a new ``price`` column.

    Leaves the database at head with two migrations applied.
    """
    project.write(PRODUCT)
    project.run_ok("init")
    project.run_ok("migrate", "-m", "initial")
    project.run_ok("upgrade")
    project.add_products("Lamp", "Desk")

    project.write(PRODUCT_WITH_PRICE)
    result = project.run_ok("migrate", "-m", "add price")
    assert "Wrote migration" in result.output
    project.run_ok("upgrade")


def assert_no_change_at_head(project: MigrationsProject, dialect: str) -> None:
    """Bring the database to head for ``no_change_model``, then migrate again."""
    project.write(no_change_model(dialect))
    project.run_ok("init")
    project.run_ok("migrate", "-m", "initial")
    project.run_ok("upgrade")
    written = project.versions()
    assert len(written) == 1

    result = project.run_ok("migrate", "-m", "nothing")

    assert "No changes detected; no migration written." in result.output
    assert project.versions() == written


def assert_check_matches_at_head(project: MigrationsProject, dialect: str) -> None:
    """Bring the database to head for ``no_change_model``, then run ``check``."""
    project.write(no_change_model(dialect))
    project.run_ok("init")
    project.run_ok("migrate", "-m", "initial")
    project.run_ok("upgrade")

    assert_check_is_clean(project)


def columns(url: str, table: str, schema: str | None = None) -> set[str]:
    """Return the column names of ``table``, reflected from the database."""
    engine = sqlalchemy.create_engine(url)
    try:
        return {
            column["name"]
            for column in sqlalchemy.inspect(engine).get_columns(table, schema=schema)
        }
    finally:
        engine.dispose()


def unique_constraints(url: str, table: str) -> dict[str | None, list[str]]:
    """Return the columns of each unique constraint on ``table``, by name.

    The identifier's unique constraint is left out. SQLite reports it unnamed.
    """
    engine = sqlalchemy.create_engine(url)
    try:
        return {
            constraint["name"]: constraint["column_names"]
            for constraint in sqlalchemy.inspect(engine).get_unique_constraints(table)
            if constraint["column_names"] != ["id"]
        }
    finally:
        engine.dispose()


def migrate_unique_sku(project: MigrationsProject) -> Path:
    """Bring ``product`` to head with a plain ``sku``, then make ``sku`` unique.

    Returns the migration that adds the unique constraint, applied.
    """
    project.write(PRODUCT_WITH_SKU)
    project.run_ok("init")
    project.run_ok("migrate", "-m", "initial")
    project.run_ok("upgrade")

    project.write(PRODUCT_WITH_UNIQUE_SKU)
    project.run_ok("migrate", "-m", "unique sku")
    project.run_ok("upgrade")
    return next(v for v in project.versions() if "unique_sku" in v.name)


def migrate_long_unique_field(project: MigrationsProject) -> Path:
    """Bring ``product`` to head, then add a unique field with a long name.

    Returns the migration that adds the field, applied.
    """
    project.write(PRODUCT_WITH_SKU)
    project.run_ok("init")
    project.run_ok("migrate", "-m", "initial")
    project.run_ok("upgrade")

    project.write(PRODUCT_WITH_LONG_UNIQUE_FIELD)
    project.run_ok("migrate", "-m", "long field")
    project.run_ok("upgrade")
    return next(v for v in project.versions() if "long_field" in v.name)


def assert_check_is_clean(project: MigrationsProject) -> None:
    result = project.run("check")
    assert result.exit_code == 0, result.output
    assert result.stdout.strip() == "The database matches the table definitions."


def setup_and_stamp_head(project: MigrationsProject, model: str) -> None:
    """Create the tables with ``db setup``, then stamp the database at head."""
    project.write(model)
    project.run_ok("init")
    project.run_ok("migrate", "-m", "initial")
    project.run_ok("setup")
    project.alembic("-c", "migrations/alembic.ini", "stamp", "head")


def table_names(url: str, schema: str | None = None) -> set[str]:
    engine = sqlalchemy.create_engine(url)
    try:
        return set(sqlalchemy.inspect(engine).get_table_names(schema=schema))
    finally:
        engine.dispose()


def row_count(url: str, table: str) -> int:
    engine = sqlalchemy.create_engine(url)
    try:
        with engine.connect() as connection:
            quoted = engine.dialect.identifier_preparer.quote_identifier(table)
            return int(
                connection.execute(
                    sqlalchemy.text(f"SELECT COUNT(*) FROM {quoted}")
                ).scalar_one()
            )
    finally:
        engine.dispose()


def revision_id(migration: Path) -> str:
    """Return the ``revision`` of a migration file."""
    match = re.search(
        r"^revision(?:: str)? = ['\"](\w+)['\"]",
        migration.read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    assert match is not None
    return match.group(1)


def pass_copy_from(
    migration: Path, table: str, *items: str, function: str = "upgrade"
) -> None:
    """Add ``copy_from=<table>`` to the one batch block in ``function``.

    ``items`` are constraints and indexes to add to the table, as source.
    """
    source = migration.read_text(encoding="utf-8")
    upgrade, separator, downgrade = source.partition("def downgrade()")
    assert separator
    bodies = {"upgrade": upgrade, "downgrade": downgrade}
    call = "op.batch_alter_table('product', schema=None"
    assert bodies[function].count(call) == 1
    table = ", ".join([table.removesuffix(")"), *items]) + ")"
    bodies[function] = bodies[function].replace(call, f"{call}, copy_from={table}")
    migration.write_text(
        bodies["upgrade"] + separator + bodies["downgrade"], encoding="utf-8"
    )


def execute(url: str, *statements: str) -> None:
    """Run each SQL statement in one transaction."""
    engine = sqlalchemy.create_engine(url)
    try:
        with engine.begin() as connection:
            for statement in statements:
                connection.execute(sqlalchemy.text(statement))
    finally:
        engine.dispose()


def add_unowned_table(url: str) -> None:
    """Create ``legacy_invoice``, a table no domain defines, with one row."""
    execute(
        url,
        "CREATE TABLE legacy_invoice (id INTEGER)",
        "INSERT INTO legacy_invoice VALUES (1)",
    )


def assert_db_drop_leaves_the_unowned_table(
    project: MigrationsProject, url: str
) -> None:
    """Create the ``product`` table with ``db setup`` and drop it with ``db drop``.

    Each command loads the domain again, as a new process does. ``url`` names a
    database made for the test, because the drop deletes tables.
    """
    project.write(PRODUCT)
    project.run_ok("setup")
    add_unowned_table(url)
    assert table_names(url) == {"product", "legacy_invoice"}

    result = project.run_ok("drop", "--yes")

    assert "Database tables dropped successfully." in result.output
    assert table_names(url) == {"legacy_invoice"}
    assert row_count(url, "legacy_invoice") == 1


def _database_name() -> str:
    return f"protean_migrations_{uuid.uuid4().hex[:12]}"


@contextlib.contextmanager
def fresh_database(server_url: str) -> Iterator[str]:
    """Create an empty database on the server of ``server_url`` and yield its URL.

    The database is dropped afterwards. Works on PostgreSQL, MySQL, MariaDB and
    SQL Server.
    """
    name = _database_name()
    admin = sqlalchemy.create_engine(server_url, isolation_level="AUTOCOMMIT")
    dialect = admin.dialect.name
    try:
        with admin.connect() as connection:
            connection.execute(sqlalchemy.text(f"CREATE DATABASE {name}"))
        try:
            yield (
                make_url(server_url)
                .set(database=name)
                .render_as_string(hide_password=False)
            )
        finally:
            with admin.connect() as connection:
                if dialect == "postgresql":
                    connection.execute(
                        sqlalchemy.text(f"DROP DATABASE {name} WITH (FORCE)")
                    )
                elif dialect == "mssql":
                    connection.execute(
                        sqlalchemy.text(
                            f"ALTER DATABASE {name} SET SINGLE_USER "
                            "WITH ROLLBACK IMMEDIATE"
                        )
                    )
                    connection.execute(sqlalchemy.text(f"DROP DATABASE {name}"))
                else:
                    connection.execute(sqlalchemy.text(f"DROP DATABASE {name}"))
    finally:
        admin.dispose()
