import re
import textwrap

import pytest
import sqlalchemy
from sqlalchemy import (
    CheckConstraint,
    Column,
    Computed,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects import postgresql

pytest.importorskip("alembic")
from alembic.autogenerate import produce_migrations, render_python_code
from alembic.operations import Operations, ops
from alembic.runtime.migration import MigrationContext

from protean.adapters.database.schema_migrator.autogenerate import (
    _compare,
    _Comparison,
    _copies_table,
    _diff_line,
    _drop_primary_key_nullability,
    _index_names,
    _name_unique_constraints,
    _OwnedTables,
    _qualified,
    configure_options,
    render_item,
)
from protean.adapters.database.sqlalchemy import _max_identifier_length
from protean.exceptions import ConfigurationError

pytestmark = [pytest.mark.sqlite, pytest.mark.no_test_domain]


@pytest.fixture
def metadata():
    metadata = MetaData()
    Table("product", metadata, Column("id", String(36), primary_key=True))
    return metadata


def render_migration(connection, metadata):
    """Return the source of the upgrade and of the downgrade for ``metadata``."""
    context = MigrationContext.configure(
        connection, opts=configure_options(metadata, "sqlite", connection)
    )
    script = produce_migrations(context, metadata)
    _Comparison(metadata, connection).process_revision_directives(
        context, None, [script]
    )
    upgrade, downgrade = (
        render_python_code(container, render_as_batch=True, migration_context=context)
        for container in (script.upgrade_ops, script.downgrade_ops)
    )
    return upgrade, downgrade


def run_rendered(connection, metadata, source):
    """Run ``source``, the body of a migration function, on ``connection``."""
    context = MigrationContext.configure(
        connection, opts=configure_options(metadata, "sqlite", connection)
    )
    # The first line comes unindented, and the rest indented for a function body.
    exec(
        textwrap.dedent(f"    {source}"), {"op": Operations(context), "sa": sqlalchemy}
    )


class TestIndexNames:
    def test_reads_the_indexes_of_an_attached_sqlite_schema(self):
        engine = sqlalchemy.create_engine("sqlite://")
        with engine.connect() as connection:
            connection.execute(text("ATTACH DATABASE ':memory:' AS shop"))
            connection.execute(text("CREATE TABLE shop.product (name TEXT)"))
            connection.execute(
                text("CREATE INDEX shop.ix_lower_name ON product (lower(name))")
            )

            assert _index_names(connection, "product", "shop") == {"ix_lower_name"}
            assert _index_names(connection, "product", None) == set()


class TestDropPrimaryKeyNullability:
    def test_an_absent_container_is_left_alone(self, metadata):
        _drop_primary_key_nullability(_OwnedTables(metadata, None), None)

    def test_a_primary_key_op_that_changes_more_keeps_the_other_change(self, metadata):
        op = ops.AlterColumnOp(
            "product",
            "id",
            modify_nullable=False,
            existing_type=String(36),
            modify_type=String(50),
        )
        container = ops.UpgradeOps(ops=[op])

        _drop_primary_key_nullability(_OwnedTables(metadata, None), container)

        assert container.ops == [op]
        assert op.modify_nullable is None
        assert isinstance(op.modify_type, String)

    def test_a_primary_key_op_that_only_changes_nullability_is_removed(self, metadata):
        op = ops.AlterColumnOp("product", "id", modify_nullable=False)
        container = ops.UpgradeOps(ops=[op])

        _drop_primary_key_nullability(_OwnedTables(metadata, None), container)

        assert container.ops == []


class TestProcessRevisionDirectives:
    def test_a_script_without_upgrade_ops_is_left_alone(self, metadata):
        script = ops.MigrationScript(rev_id="abc", upgrade_ops=[], downgrade_ops=[])
        directives = [script]

        _Comparison(metadata, None).process_revision_directives(None, None, directives)

        assert directives == [script]


def modify(*children):
    return ops.ModifyTableOps("product", list(children))


class TestCopiesTable:
    def test_a_plain_added_column_or_an_index_change_does_not_copy(self):
        op = modify(
            ops.AddColumnOp("product", Column("stock", Integer)),
            ops.CreateIndexOp("ix_stock", "product", ["stock"]),
            ops.DropIndexOp("ix_old", "product"),
        )

        assert _copies_table(op) is False

    def test_a_changed_column_copies(self):
        assert _copies_table(modify(ops.AlterColumnOp("product", "name"))) is True

    def test_an_added_column_with_an_sql_default_copies(self):
        column = Column("stock", Integer, server_default=text("0"))

        assert _copies_table(modify(ops.AddColumnOp("product", column))) is True

    def test_an_added_column_with_a_literal_default_does_not_copy(self):
        column = Column("stock", Integer, server_default="0")

        assert _copies_table(modify(ops.AddColumnOp("product", column))) is False

    def test_an_added_stored_computed_column_copies(self):
        column = Column("double", Integer, Computed("stock * 2", persisted=True))

        assert _copies_table(modify(ops.AddColumnOp("product", column))) is True

    def test_an_added_virtual_computed_column_does_not_copy(self):
        column = Column("double", Integer, Computed("stock * 2"))

        assert _copies_table(modify(ops.AddColumnOp("product", column))) is False


class TestQualified:
    def test_names_the_schema_of_an_attached_database(self):
        engine = sqlalchemy.create_engine("sqlite://")
        with engine.connect() as connection:
            assert _qualified(connection, "ix_name", None) == "ix_name"
            assert _qualified(connection, "ix_name", "shop") == "shop.ix_name"
            assert _qualified(connection, "ix name", "my shop") == '"my shop"."ix name"'


class TestDiffLine:
    @pytest.fixture
    def order(self):
        return Table(
            "order",
            MetaData(),
            Column("id", String(36), primary_key=True),
            Column("name", String(50)),
            Column("customer_id", String(36)),
        )

    @pytest.fixture
    def owned(self, order):
        return _OwnedTables(order.metadata, None)

    def test_a_table(self, order, owned):
        assert _diff_line(("add_table", order), owned) == "add_table order"

    def test_a_column(self, order, owned):
        diff = ("remove_column", None, "order", order.c.name)

        assert _diff_line(diff, owned) == "remove_column order.name"

    def test_a_column_change_names_the_column(self, order, owned):
        diff = ("modify_type", None, "order", "name", {}, String(50), String(100))

        assert _diff_line(diff, owned) == "modify_type order.name"

    def test_an_index(self, order, owned):
        index = Index("ix_order_name", order.c.name)

        assert (
            _diff_line(("add_index", index), owned) == "add_index order.ix_order_name"
        )

    def test_a_named_constraint(self, order, owned):
        constraint = UniqueConstraint(order.c.name, name="uq_order_name")
        order.append_constraint(constraint)

        assert (
            _diff_line(("remove_constraint", constraint), owned)
            == "remove_constraint order.uq_order_name"
        )

    def test_an_unnamed_foreign_key(self, order, owned):
        constraint = ForeignKeyConstraint([order.c.customer_id], ["customer.id"])
        order.append_constraint(constraint)

        assert _diff_line(("add_fk", constraint), owned) == "add_fk order.customer_id"

    def test_an_unnamed_constraint_on_two_columns(self, order, owned):
        constraint = UniqueConstraint(order.c.name, order.c.customer_id)
        order.append_constraint(constraint)

        assert (
            _diff_line(("add_constraint", constraint), owned)
            == "add_constraint order.name,customer_id"
        )

    def test_a_table_in_another_schema_is_named_with_its_schema(self, owned):
        archive = Table(
            "archive",
            MetaData(),
            Column("title", String(50)),
            Column("note", String(50)),
            schema="reporting",
        )
        constraint = UniqueConstraint(archive.c.title, archive.c.note)
        archive.append_constraint(constraint)

        assert (
            _diff_line(("add_table", archive), owned) == "add_table reporting.archive"
        )
        assert (
            _diff_line(("add_constraint", constraint), owned)
            == "add_constraint reporting.archive.title,note"
        )
        assert (
            _diff_line(("modify_type", "reporting", "archive", "note"), owned)
            == "modify_type reporting.archive.note"
        )

    def test_an_unnamed_constraint_without_columns(self, order, owned):
        constraint = CheckConstraint("length(name) > 0")
        order.append_constraint(constraint)

        assert (
            _diff_line(("add_constraint", constraint), owned) == "add_constraint order"
        )


class TestCompare:
    @pytest.fixture
    def connection(self):
        engine = sqlalchemy.create_engine("sqlite://")
        with engine.connect() as connection:
            connection.execute(
                text(
                    "CREATE TABLE product (id VARCHAR(36) NOT NULL PRIMARY KEY, "
                    "name VARCHAR(50) NOT NULL)"
                )
            )
            yield connection
        engine.dispose()

    def compare(self, connection, metadata):
        context = MigrationContext.configure(
            connection, opts=configure_options(metadata, "sqlite", connection)
        )
        return _compare(context, metadata)

    def test_drops_a_nullability_change_on_the_primary_key(self, connection):
        metadata = MetaData()
        Table(
            "product",
            metadata,
            Column("id", String(36), primary_key=True, nullable=True),
            Column("name", String(50), nullable=False),
        )

        assert self.compare(connection, metadata) == []

    def test_reports_a_nullability_change_on_another_column(self, connection):
        metadata = MetaData()
        Table(
            "product",
            metadata,
            Column("id", String(36), primary_key=True, nullable=True),
            Column("name", String(50), nullable=True),
        )

        assert self.compare(connection, metadata) == ["modify_nullable product.name"]


class TestCompareAcrossSchemas:
    """``_compare`` with a second SQLite database attached as ``reporting``.

    The provider owns ``product`` in the default schema and ``archive`` in
    ``reporting``. An unrelated ``archive`` table sits in the default schema.
    """

    @pytest.fixture
    def connection(self, tmp_path):
        engine = sqlalchemy.create_engine(f"sqlite:///{tmp_path / 'shop.db'}")
        reporting = tmp_path / "reporting.db"

        @sqlalchemy.event.listens_for(engine, "connect")
        def attach(dbapi_connection, record):
            dbapi_connection.execute(f"ATTACH DATABASE '{reporting}' AS reporting")

        with engine.connect() as connection:
            connection.execute(
                text("CREATE TABLE product (id VARCHAR(36) NOT NULL PRIMARY KEY)")
            )
            connection.execute(text("CREATE TABLE archive (other INTEGER)"))
            yield connection
        engine.dispose()

    def metadata(self, *archive_columns):
        metadata = MetaData()
        Table("product", metadata, Column("id", String(36), primary_key=True))
        Table(
            "archive",
            metadata,
            Column("id", String(36), primary_key=True, nullable=True),
            *archive_columns,
            schema="reporting",
        )
        return metadata

    def compare(self, connection, metadata):
        context = MigrationContext.configure(
            connection, opts=configure_options(metadata, "sqlite", connection)
        )
        return _compare(context, metadata)

    def create_archive(self, connection):
        connection.execute(
            text(
                "CREATE TABLE reporting.archive "
                "(id VARCHAR(36) NOT NULL PRIMARY KEY, title VARCHAR(50))"
            )
        )

    def test_an_existing_table_in_the_second_schema_has_no_differences(
        self, connection
    ):
        self.create_archive(connection)

        metadata = self.metadata(Column("title", String(50)))

        assert self.compare(connection, metadata) == []

    def test_a_missing_table_in_the_second_schema_is_named_with_its_schema(
        self, connection
    ):
        metadata = self.metadata(Column("title", String(50)))

        assert self.compare(connection, metadata) == ["add_table reporting.archive"]

    def test_a_missing_table_in_the_provider_schema_is_named_alone(self, connection):
        self.create_archive(connection)
        metadata = self.metadata(Column("title", String(50)))
        Table("order", metadata, Column("id", String(36), primary_key=True))

        assert self.compare(connection, metadata) == ["add_table order"]

    def test_a_column_change_in_the_second_schema_is_named_with_its_schema(
        self, connection
    ):
        self.create_archive(connection)
        metadata = self.metadata(
            Column("title", String(50)), Column("note", String(50))
        )

        assert self.compare(connection, metadata) == [
            "add_column reporting.archive.note"
        ]

    def test_two_owned_tables_of_one_name_are_compared_each_in_its_schema(
        self, connection
    ):
        self.create_archive(connection)
        metadata = self.metadata(Column("title", String(50)))
        Table("archive", metadata, Column("other", Integer, primary_key=True))

        assert self.compare(connection, metadata) == []

    def test_a_foreign_key_to_another_schema_is_not_compared(self, connection):
        self.create_archive(connection)
        metadata = self.metadata(
            Column("title", String(50)),
            Column("product_id", String(36), ForeignKey("product.id")),
        )
        connection.execute(
            text("ALTER TABLE reporting.archive ADD COLUMN product_id VARCHAR(36)")
        )

        assert self.compare(connection, metadata) == []

    def test_a_foreign_key_in_one_schema_is_compared(self, connection):
        metadata = self.metadata(Column("title", String(50)))
        Table(
            "archive",
            metadata,
            Column("other", Integer, primary_key=True),
            Column("product_id", String(36), ForeignKey("product.id")),
        )
        connection.execute(text("DROP TABLE archive"))
        connection.execute(
            text(
                "CREATE TABLE archive "
                "(other INTEGER PRIMARY KEY, product_id VARCHAR(36))"
            )
        )
        self.create_archive(connection)

        assert self.compare(connection, metadata) == ["add_fk archive.product_id"]

    def test_an_index_in_the_second_schema_is_named_with_its_schema(self, connection):
        self.create_archive(connection)
        connection.execute(
            text("CREATE INDEX reporting.ix_archive_title ON archive (title)")
        )
        metadata = self.metadata(Column("title", String(50)))

        # The reflected index is not declared, so autogenerate drops it.
        assert self.compare(connection, metadata) == [
            "remove_index reporting.archive.ix_archive_title"
        ]

    def create_two_archives_with_a_unique_title(self, connection):
        connection.execute(text("DROP TABLE archive"))
        for table in ("archive", "reporting.archive"):
            connection.execute(
                text(
                    f"CREATE TABLE {table} (id VARCHAR(36) NOT NULL PRIMARY KEY, "
                    "title VARCHAR(50), UNIQUE (title))"
                )
            )

    def unique_columns(self, connection, schema):
        constraints = sqlalchemy.inspect(connection).get_unique_constraints(
            "archive", schema=schema
        )
        return [constraint["column_names"] for constraint in constraints]

    @pytest.mark.parametrize("default_archive_is_owned", [False, True])
    def test_a_migration_changes_the_table_in_its_own_schema(
        self, connection, default_archive_is_owned
    ):
        self.create_two_archives_with_a_unique_title(connection)
        metadata = self.metadata(Column("title", String(50)))
        if default_archive_is_owned:
            # Its longer ``title`` gives the default schema's table a change too.
            Table(
                "archive",
                metadata,
                Column("id", String(36), primary_key=True),
                Column("title", String(80), unique=True),
            )

        upgrade, downgrade = render_migration(connection, metadata)
        run_rendered(connection, metadata, upgrade)

        assert self.unique_columns(connection, "reporting") == []
        assert self.unique_columns(connection, None) == [["title"]]
        assert self.compare(connection, metadata) == []

        run_rendered(connection, metadata, downgrade)

        assert self.unique_columns(connection, "reporting") == [["title"]]
        assert self.unique_columns(connection, None) == [["title"]]

    def test_an_unnamed_unique_constraint_is_named_with_its_schema(self, connection):
        """The unowned ``archive`` in the default schema holds one too."""
        connection.execute(text("DROP TABLE archive"))
        connection.execute(text("CREATE TABLE archive (other INTEGER, UNIQUE (other))"))
        connection.execute(
            text(
                "CREATE TABLE reporting.archive "
                "(id VARCHAR(36) NOT NULL PRIMARY KEY, title VARCHAR(50), "
                "UNIQUE (title))"
            )
        )
        metadata = self.metadata(Column("title", String(50)))

        assert self.compare(connection, metadata) == [
            "remove_constraint reporting.archive.title"
        ]


class TestCompareASchemaTheDatabaseLacks:
    def test_a_table_in_the_schema_is_reported_missing(self):
        engine = sqlalchemy.create_engine("sqlite://")
        metadata = MetaData()
        Table(
            "archive",
            metadata,
            Column("id", String(36), primary_key=True),
            schema="reporting",
        )
        with engine.connect() as connection:
            context = MigrationContext.configure(
                connection, opts=configure_options(metadata, "sqlite", connection)
            )

            assert _compare(context, metadata) == ["add_table reporting.archive"]


class TestOwnedTables:
    def test_a_table_in_the_default_schema_is_named_with_it_when_the_provider_is_not(
        self,
    ):
        engine = sqlalchemy.create_engine("sqlite://")
        metadata = MetaData(schema="shop")
        with engine.connect() as connection:
            owned = _OwnedTables(metadata, connection)

        assert owned.label("main", "archive") == "main.archive"
        assert owned.label(None, "archive") == "main.archive"
        assert owned.label("shop", "archive") == "archive"

    def test_offline_a_schema_is_compared_as_it_is_written(self):
        metadata = MetaData(schema="shop")
        Table("archive", metadata, Column("id", Integer, primary_key=True))
        owned = _OwnedTables(metadata, None)

        assert owned.table("shop", "archive") is metadata.tables["shop.archive"]
        assert owned.table(None, "archive") is None
        assert owned.label(None, "archive") == "archive"
        assert owned.label("other", "archive") == "other.archive"


class TestRenderItem:
    @pytest.fixture
    def connection(self):
        engine = sqlalchemy.create_engine("sqlite://")
        with engine.connect() as connection:
            yield connection
        engine.dispose()

    def test_a_postgresql_json_base_keeps_its_sqlite_variant(self, connection):
        metadata = MetaData()
        Table(
            "event",
            metadata,
            Column("id", Integer, primary_key=True),
            Column(
                "data", postgresql.JSONB().with_variant(sqlalchemy.JSON(), "sqlite")
            ),
        )
        context = MigrationContext.configure(
            connection, opts=configure_options(metadata, "sqlite", connection)
        )
        source = render_python_code(
            produce_migrations(context, metadata).upgrade_ops,
            render_item=render_item,
            migration_context=context,
        )
        assert (
            "postgresql.JSONB(astext_type=sa.Text())"
            ".with_variant(sa.JSON(), 'sqlite')" in source
        )

        exec(
            textwrap.dedent("    " + source),
            {"op": Operations(context), "sa": sqlalchemy, "postgresql": postgresql},
        )

        [_, data] = sqlalchemy.inspect(connection).get_columns("event")
        assert isinstance(data["type"], sqlalchemy.JSON)
        assert _compare(context, metadata) == []


def unique_ops(table_name, *columns):
    """Return the create and drop ops of an unnamed unique constraint."""
    table = Table(
        table_name,
        MetaData(),
        *(Column(name, String(20)) for name in columns),
        UniqueConstraint(*columns),
    )
    [constraint] = [c for c in table.constraints if isinstance(c, UniqueConstraint)]
    return (
        ops.AddConstraintOp.from_constraint(constraint),
        ops.DropConstraintOp.from_constraint(constraint),
    )


class TestNameUniqueConstraints:
    def test_an_unnamed_constraint_gets_the_table_and_columns(self):
        create, drop = unique_ops("product", "sku")

        _name_unique_constraints(ops.UpgradeOps(ops=[create]), 63)
        _name_unique_constraints(ops.DowngradeOps(ops=[drop]), 63)

        assert create.constraint_name == "product_sku_key"
        assert drop.constraint_name == "product_sku_key"
        assert drop.to_constraint().name == "product_sku_key"

    def test_a_multi_column_constraint_joins_its_columns(self):
        create, _ = unique_ops("product", "vendor", "sku")

        _name_unique_constraints(ops.UpgradeOps(ops=[create]), 63)

        assert create.constraint_name == "product_vendor_sku_key"

    @pytest.mark.parametrize("max_length", [63, 64])
    def test_a_long_name_is_shortened_alike_in_both_directions(self, max_length):
        create, drop = unique_ops("t" * 40, "c" * 40)

        _name_unique_constraints(ops.UpgradeOps(ops=[create]), max_length)
        _name_unique_constraints(ops.DowngradeOps(ops=[drop]), max_length)

        assert len(create.constraint_name) == max_length
        assert re.fullmatch(r"t+_c+_[0-9a-f]{8}", create.constraint_name)
        assert drop.constraint_name == create.constraint_name

    def test_a_multibyte_name_is_shortened_by_its_bytes(self):
        # 41 characters and 69 bytes: PostgreSQL would cut both names to the
        # same 63 bytes.
        create_a, _ = unique_ops("product", "é" * 28 + "a")
        create_b, _ = unique_ops("product", "é" * 28 + "b")

        _name_unique_constraints(ops.UpgradeOps(ops=[create_a, create_b]), 63)

        for name in (create_a.constraint_name, create_b.constraint_name):
            assert len(name.encode()) <= 63
            assert re.fullmatch(r"product_é+_[0-9a-f]{8}", name)
        assert create_a.constraint_name != create_b.constraint_name

    def test_ops_inside_a_batch_are_named(self):
        create, drop = unique_ops("product", "sku")
        upgrade = ops.UpgradeOps(ops=[ops.ModifyTableOps("product", [create])])
        downgrade = ops.DowngradeOps(ops=[ops.ModifyTableOps("product", [drop])])

        _name_unique_constraints(upgrade, 63)
        _name_unique_constraints(downgrade, 63)

        assert create.constraint_name == "product_sku_key"
        assert drop.constraint_name == "product_sku_key"

    def test_a_named_constraint_keeps_its_name(self):
        create = ops.CreateUniqueConstraintOp("uq_sku", "product", ["sku"])
        drop = ops.DropConstraintOp("uq_sku", "product", "unique")

        _name_unique_constraints(ops.UpgradeOps(ops=[create, drop]), 63)

        assert create.constraint_name == "uq_sku"
        assert drop.constraint_name == "uq_sku"

    @pytest.mark.parametrize("type_", ["foreignkey", "check", "primary"])
    def test_another_kind_of_constraint_is_left_unnamed(self, type_):
        _, unique_drop = unique_ops("product", "sku")
        drop = ops.DropConstraintOp(
            None, "product", type_, _reverse=unique_drop._reverse
        )

        _name_unique_constraints(ops.UpgradeOps(ops=[drop]), 63)

        assert drop.constraint_name is None

    def test_a_drop_with_no_columns_is_left_unnamed(self):
        drop = ops.DropConstraintOp(None, "product", "unique")

        _name_unique_constraints(ops.UpgradeOps(ops=[drop]), 63)

        assert drop.constraint_name is None

    def test_an_absent_container_is_left_alone(self):
        _name_unique_constraints(None, 63)


class TestRemovedUnnamedUniques:
    """A SQLite ``product`` table whose unique constraints differ from the model's."""

    @pytest.fixture
    def connection(self):
        engine = sqlalchemy.create_engine("sqlite://")
        with engine.connect() as connection:
            yield connection
        engine.dispose()

    def create_product(self, connection, *constraints):
        body = ", ".join(
            [
                "id VARCHAR(36) NOT NULL PRIMARY KEY",
                "vendor VARCHAR(20)",
                "sku VARCHAR(20)",
                *constraints,
            ]
        )
        connection.execute(text(f"CREATE TABLE product ({body})"))

    def model(self, *constraints):
        metadata = MetaData()
        Table(
            "product",
            metadata,
            Column("id", String(36), primary_key=True),
            Column("vendor", String(20)),
            Column("sku", String(20)),
            *constraints,
        )
        return metadata

    def compare(self, connection, metadata):
        context = MigrationContext.configure(
            connection, opts=configure_options(metadata, "sqlite", connection)
        )
        return _compare(context, metadata)

    def test_each_constraint_the_model_lacks_is_reported(self, connection):
        self.create_product(connection, "UNIQUE (vendor, sku)", "UNIQUE (sku)")

        assert self.compare(connection, self.model()) == [
            "remove_constraint product.sku",
            "remove_constraint product.vendor,sku",
        ]

    def test_a_constraint_on_the_primary_key_is_not_reported(self, connection):
        self.create_product(connection, "UNIQUE (id)")

        assert self.compare(connection, self.model()) == []

    def test_a_constraint_on_the_old_primary_key_is_not_reported(self, connection):
        """The model moves the identifier from ``id`` to ``sku``."""
        self.create_product(connection, "UNIQUE (id)", "UNIQUE (sku)")
        metadata = MetaData()
        Table(
            "product",
            metadata,
            Column("id", String(36), nullable=False),
            Column("vendor", String(20)),
            Column("sku", String(20), primary_key=True, nullable=True),
        )

        assert self.compare(connection, metadata) == []

    def test_a_named_constraint_on_the_primary_key_is_compared_off_sqlite(self):
        metadata = self.model()
        reflected = Table(
            "product",
            MetaData(),
            Column("id", String(36), primary_key=True),
            UniqueConstraint("id", name="uq_id"),
        )
        constraint = next(
            c for c in reflected.constraints if isinstance(c, UniqueConstraint)
        )
        lines = {
            dialect: _Comparison(
                metadata, sqlalchemy.create_mock_engine(f"{dialect}://", None)
            ).include_object(constraint, "uq_id", "unique_constraint", True, None)
            for dialect in ("sqlite", "postgresql")
        }

        assert lines == {"sqlite": False, "postgresql": True}

    @pytest.mark.parametrize(
        "constraints",
        [
            ("UNIQUE (a_b, c)", "UNIQUE (a, b_c)"),
            ("UNIQUE (a_b, c)", "CONSTRAINT product_a_b_c_key UNIQUE (a, b_c)"),
        ],
    )
    def test_two_constraints_that_would_share_a_name_are_refused(
        self, connection, constraints
    ):
        names = ("a_b", "c", "a", "b_c")
        self.create_product(
            connection, *(f"{name} VARCHAR(20)" for name in names), *constraints
        )
        metadata = self.model(
            *(Column(name, String(20)) for name in names),
            UniqueConstraint("a", "b_c", name=None),
        )

        with pytest.raises(ConfigurationError) as exc:
            render_migration(connection, metadata)

        message = str(exc.value)
        assert "Table 'product'" in message
        assert "(a_b, c)" in message
        assert "(a, b_c)" in message
        assert "'product_a_b_c_key'" in message

    def test_an_added_constraint_that_would_share_a_name_is_refused(self, connection):
        names = ("a_b", "c", "a", "b_c")
        self.create_product(
            connection, *(f"{name} VARCHAR(20)" for name in names), "UNIQUE (a_b, c)"
        )
        metadata = self.model(
            *(Column(name, String(20)) for name in names),
            UniqueConstraint("a_b", "c", name=None),
            UniqueConstraint("a", "b_c", name=None),
        )

        with pytest.raises(ConfigurationError, match="'product_a_b_c_key'"):
            render_migration(connection, metadata)

    @pytest.mark.parametrize(
        "constraint",
        ["UNIQUE (a_b, c)", "CONSTRAINT product_a_b_c_key UNIQUE (a_b, c)"],
    )
    def test_a_constraint_can_take_the_name_of_the_one_it_replaces(
        self, connection, constraint
    ):
        names = ("a_b", "c", "a", "b_c")
        self.create_product(
            connection, *(f"{name} VARCHAR(20)" for name in names), constraint
        )
        metadata = self.model(
            *(Column(name, String(20)) for name in names),
            UniqueConstraint("a", "b_c", name=None),
        )

        def constraints():
            return [
                (constraint["name"], constraint["column_names"])
                for constraint in sqlalchemy.inspect(connection).get_unique_constraints(
                    "product"
                )
            ]

        upgrade, downgrade = render_migration(connection, metadata)
        run_rendered(connection, metadata, upgrade)

        assert constraints() == [("product_a_b_c_key", ["a", "b_c"])]
        assert self.compare(connection, metadata) == []

        run_rendered(connection, metadata, downgrade)

        assert constraints() == [("product_a_b_c_key", ["a_b", "c"])]

    @pytest.mark.parametrize(
        ("name", "lines"),
        [(None, []), ("uq_vendor_sku", ["add_constraint product.uq_vendor_sku"])],
    )
    def test_a_constraint_matches_the_model_by_its_columns(
        self, connection, name, lines
    ):
        """No line reports a removal. Alembic reports a name the database lacks."""
        self.create_product(connection, "UNIQUE (vendor, sku)")
        metadata = self.model(UniqueConstraint("sku", "vendor", name=name))

        assert self.compare(connection, metadata) == lines

    def test_a_unique_index_does_not_match_a_constraint(self, connection):
        self.create_product(connection, "UNIQUE (sku)")
        connection.execute(text("CREATE UNIQUE INDEX ix_sku ON product (sku)"))
        metadata = self.model(Index("ix_sku", "sku", unique=True))

        assert self.compare(connection, metadata) == ["remove_constraint product.sku"]

    def test_a_named_constraint_is_reported_once(self, connection):
        self.create_product(connection, "CONSTRAINT uq_sku UNIQUE (sku)")

        assert self.compare(connection, self.model()) == [
            "remove_constraint product.uq_sku"
        ]

    def test_the_rendered_upgrade_drops_each_constraint(self, connection):
        self.create_product(
            connection, "UNIQUE (id)", "UNIQUE (vendor, sku)", "UNIQUE (sku)"
        )

        metadata = self.model()
        source, _ = render_migration(connection, metadata)

        assert (
            "with op.batch_alter_table('product', schema=None, naming_convention="
            "{'uq': '%(table_name)s_%(column_0_N_name)s_key'}) as batch_op:" in source
        )
        run_rendered(connection, metadata, source)
        constraints = sqlalchemy.inspect(connection).get_unique_constraints("product")
        assert [constraint["column_names"] for constraint in constraints] == [["id"]]
        assert self.compare(connection, metadata) == []

    def test_an_unaffected_table_renders_as_alembic_does(self, connection):
        self.create_product(connection, "UNIQUE (sku)")
        connection.execute(
            text(
                "CREATE TABLE vendor "
                "(id VARCHAR(36) NOT NULL PRIMARY KEY, name VARCHAR(20))"
            )
        )
        metadata = self.model()
        Table(
            "vendor",
            metadata,
            Column("id", String(36), primary_key=True),
            Column("name", String(40)),
        )

        source, _ = render_migration(connection, metadata)

        assert "with op.batch_alter_table('vendor', schema=None) as batch_op:" in source
        assert source.count("naming_convention=") == 1


class TestMaxIdentifierLength:
    def test_mysql_and_mariadb_allow_64(self):
        from sqlalchemy.dialects import mysql

        dialect = mysql.dialect()
        assert _max_identifier_length(dialect) == 64
        dialect.is_mariadb = True
        assert _max_identifier_length(dialect) == 64

    def test_another_database_uses_the_dialect_limit(self):
        assert _max_identifier_length(postgresql.dialect()) == 63
