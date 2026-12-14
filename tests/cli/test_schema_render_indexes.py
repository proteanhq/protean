import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from protean import Index, Q
from protean.cli.schema import app, write_index_ddl
from protean.core.aggregate import BaseAggregate
from protean.core.database_model import BaseDatabaseModel
from protean.exceptions import IncorrectUsageError
from protean.fields import Integer, String

runner = CliRunner()


DOMAINS = Path(__file__).parent / "domains"


class TestApplyErrors:
    def test_requires_indexes_flag(self):
        result = runner.invoke(app, ["render", "--domain=x"])
        assert result.exit_code != 0
        assert "pass --indexes" in result.output

    def test_indexes_requires_domain(self):
        result = runner.invoke(app, ["render", "--indexes"])
        assert result.exit_code != 0
        assert "requires --domain" in result.output

    def test_invalid_domain_aborts(self):
        result = runner.invoke(
            app, ["render", "--indexes", "--domain=nonexistent_module_xyz"]
        )
        assert result.exit_code != 0
        assert "Error loading Protean domain" in result.output

    @pytest.mark.parametrize("dialect", ["oracle", "postgres", "PostgreSQL"])
    def test_unknown_dialect_aborts(self, dialect):
        result = runner.invoke(
            app, ["render", "--indexes", "--domain=x", f"--dialects={dialect}"]
        )
        assert result.exit_code != 0
        # Rich wraps to the terminal width, so match without the line breaks.
        flat = " ".join(result.output.split())
        assert f"Unknown index DDL dialect '{dialect}'" in flat
        assert "mariadb, mssql, mysql, postgresql, sqlite" in flat

    def test_unknown_dialect_aborts_before_loading_the_domain(self):
        result = runner.invoke(
            app,
            [
                "render",
                "--indexes",
                "--domain=nonexistent_module_xyz",
                "--dialects=oracle",
            ],
        )
        assert result.exit_code != 0
        assert "Error loading Protean domain" not in result.output

    def test_known_dialects_pass_the_check(self):
        # A valid set gets past the dialect check and fails later, on the
        # domain load, which is what proves the check let it through.
        result = runner.invoke(
            app,
            [
                "render",
                "--indexes",
                "--domain=nonexistent_module_xyz",
                "--dialects=postgresql,sqlite",
            ],
        )
        assert result.exit_code != 0
        assert "Error loading Protean domain" in result.output


class TestMysqlKeyWidths:
    """``write_index_ddl`` pushes a domain context for the MySQL key-width guard.

    ``render_index_ddl`` runs the guard. The guard sizes an identifier column
    from the ``identity_type`` it reads off ``current_domain``.
    ``load_domain`` leaves no context pushed.
    """

    @pytest.fixture
    def keyed_domain(self, test_domain):
        @test_domain.aggregate(indexes=[Index("id", "slug", name="ix_keyed")])
        class Article(BaseAggregate):
            slug = String(max_length=64)

        test_domain.init(traverse=False)
        return test_domain

    @pytest.fixture
    def wide_domain(self, test_domain):
        @test_domain.aggregate(indexes=[Index("slug", name="ix_wide")])
        class Essay(BaseAggregate):
            slug = String(max_length=769)

        test_domain.init(traverse=False)
        return test_domain

    def test_an_index_over_the_identity_renders(self, keyed_domain, tmp_path):
        written = write_index_ddl(keyed_domain, str(tmp_path), ["mysql"])

        assert [p.name for p in written] == ["article.indexes.mysql.sql"]

    def test_an_oversized_key_is_rejected_before_any_file_is_written(
        self, wide_domain, tmp_path
    ):
        with pytest.raises(IncorrectUsageError) as exc:
            write_index_ddl(wide_domain, str(tmp_path), ["mysql"])

        assert "ix_wide" in str(exc.value)
        assert list(tmp_path.iterdir()) == []


class TestWriteIndexDDL:
    @pytest.fixture
    def shop_domain(self, test_domain):
        @test_domain.aggregate(
            indexes=[
                Index(
                    "status",
                    "priority",
                    desc=("priority",),
                    where=Q(status="active"),
                    name="ix_active",
                ),
                Index("sku", unique=True),
            ]
        )
        class Product(BaseAggregate):
            status = String(max_length=32)
            priority = Integer()
            sku = String(max_length=64)

        test_domain.init(traverse=False)
        return test_domain

    def test_writes_one_file_per_dialect(self, shop_domain, tmp_path):
        written = write_index_ddl(shop_domain, str(tmp_path), ["postgresql", "sqlite"])
        names = sorted(p.name for p in written)
        assert names == [
            "product.indexes.postgresql.sql",
            "product.indexes.sqlite.sql",
        ]

    def test_mysql_and_mariadb_are_renderable_dialects(self, shop_domain, tmp_path):
        written = write_index_ddl(shop_domain, str(tmp_path), ["mysql", "mariadb"])
        names = sorted(p.name for p in written)
        assert names == [
            "product.indexes.mariadb.sql",
            "product.indexes.mysql.sql",
        ]

    def test_an_unknown_dialect_is_rejected(self, shop_domain, tmp_path):
        with pytest.raises(IncorrectUsageError) as exc:
            write_index_ddl(shop_domain, str(tmp_path), ["postgres"])

        assert "postgres" in str(exc.value)
        assert list(tmp_path.iterdir()) == []

    def test_an_unknown_dialect_is_rejected_with_no_indexes_declared(
        self, test_domain, tmp_path
    ):
        test_domain.init(traverse=False)

        # A domain with no indexes never reaches the renderer, so the dialect
        # check has to run before the loop over registered elements. Otherwise the
        # typo goes unreported.
        with pytest.raises(IncorrectUsageError) as exc:
            write_index_ddl(test_domain, str(tmp_path), ["postgres"])

        assert "postgres" in str(exc.value)

    def test_file_contains_create_index_ddl(self, shop_domain, tmp_path):
        written = write_index_ddl(shop_domain, str(tmp_path), ["postgresql"])
        assert len(written) == 1
        content = Path(written[0]).read_text(encoding="utf-8")
        assert "CREATE INDEX ix_active" in content
        assert "WHERE status = 'active'" in content
        assert "CREATE UNIQUE INDEX uq_product_sku" in content
        assert content.startswith("-- Generated by: protean schema render --indexes")

    def test_no_indexes_writes_nothing(self, test_domain, tmp_path):
        @test_domain.aggregate
        class Plain(BaseAggregate):
            name = String(max_length=32)

        test_domain.init(traverse=False)
        assert write_index_ddl(test_domain, str(tmp_path), ["sqlite"]) == []

    def test_skips_element_with_no_statements_for_dialect(self, test_domain, tmp_path):
        # Only a postgres RawIndex: rendering for sqlite yields no statements,
        # so nothing is written for that dialect.
        @test_domain.aggregate
        class OnlyA(BaseAggregate):
            a = String(max_length=10)

        @test_domain.database_model(
            part_of=OnlyA,
            indexes=[Index.from_sql("postgresql", "CREATE INDEX x ON only_a (a)")],
        )
        class OnlyAModel(BaseDatabaseModel):
            pass

        test_domain.init(traverse=False)
        assert write_index_ddl(test_domain, str(tmp_path), ["sqlite"]) == []

    def test_dedups_by_table_name_and_dialect(self, test_domain, tmp_path):
        # Two elements sharing a table (as per-provider outbox clones do)
        # produce one file per (table name, dialect), not duplicates.
        @test_domain.aggregate(indexes=[Index("a")])
        class One(BaseAggregate):
            a = String(max_length=10)

        @test_domain.aggregate(indexes=[Index("a")])
        class Two(BaseAggregate):
            a = String(max_length=10)

        @test_domain.database_model(part_of=One, schema_name="shared")
        class OneModel(BaseDatabaseModel):
            pass

        @test_domain.database_model(part_of=Two, schema_name="shared")
        class TwoModel(BaseDatabaseModel):
            pass

        test_domain.init(traverse=False)
        written = write_index_ddl(test_domain, str(tmp_path), ["sqlite"])
        assert [p.name for p in written] == ["shared.indexes.sqlite.sql"]

    def test_a_model_table_keeps_an_element_with_the_same_schema_name(
        self, test_domain, tmp_path
    ):
        @test_domain.aggregate(indexes=[Index("email")])
        class Customer(BaseAggregate):
            email = String(max_length=100)

        @test_domain.aggregate(indexes=[Index("name")])
        class Client(BaseAggregate):
            name = String(max_length=100)

        @test_domain.database_model(part_of=Client, schema_name="customer")
        class ClientModel(BaseDatabaseModel):
            pass

        @test_domain.database_model(part_of=Customer, schema_name="crm_customers")
        class CustomerModel:
            pass

        test_domain.init(traverse=False)
        written = write_index_ddl(test_domain, str(tmp_path), ["sqlite"])

        assert sorted(path.read_text().splitlines()[-1] for path in written) == [
            "CREATE INDEX ix_crm_customers_email ON crm_customers (email);",
            "CREATE INDEX ix_customer_name ON customer (name);",
        ]


class TestRawIndexesFromTheDatabaseModel:
    """Raw SQL indexes come from the database model the dialect selects."""

    GIN = "CREATE INDEX ix_orders_tags ON orders USING gin (tags)"

    def _order(self, test_domain):
        @test_domain.aggregate(indexes=[Index("status")])
        class Order(BaseAggregate):
            status = String(max_length=32)
            tags = String(max_length=64)

        return Order

    def test_portable_and_raw_indexes_share_one_file(self, test_domain, tmp_path):
        order_cls = self._order(test_domain)

        @test_domain.database_model(
            part_of=order_cls,
            schema_name="orders",
            indexes=[Index.from_sql("postgresql", self.GIN)],
        )
        class OrderModel(BaseDatabaseModel):
            pass

        test_domain.init(traverse=False)
        written = write_index_ddl(test_domain, str(tmp_path), ["postgresql"])

        assert [p.name for p in written] == ["orders.indexes.postgresql.sql"]
        lines = written[0].read_text(encoding="utf-8").splitlines()
        assert "CREATE INDEX ix_orders_status ON orders (status);" in lines
        assert f"{self.GIN};" in lines

    def test_an_element_with_only_raw_indexes_gets_a_file(self, test_domain, tmp_path):
        @test_domain.aggregate
        class Order(BaseAggregate):
            tags = String(max_length=64)

        @test_domain.database_model(
            part_of=Order,
            schema_name="orders",
            indexes=[Index.from_sql("postgresql", self.GIN)],
        )
        class OrderModel(BaseDatabaseModel):
            pass

        test_domain.init(traverse=False)
        written = write_index_ddl(test_domain, str(tmp_path), ["postgresql"])

        assert [p.name for p in written] == ["orders.indexes.postgresql.sql"]
        assert self.GIN in written[0].read_text(encoding="utf-8")

    def test_a_model_for_the_database_type_wins_over_the_generic_model(
        self, test_domain, tmp_path
    ):
        order_cls = self._order(test_domain)

        @test_domain.database_model(
            part_of=order_cls,
            schema_name="orders",
            indexes=[
                Index.from_sql("sqlite", "CREATE INDEX ix_generic ON orders (tags)")
            ],
        )
        class OrderModel(BaseDatabaseModel):
            pass

        @test_domain.database_model(
            part_of=order_cls,
            database_type="sqlite",
            schema_name="orders",
            indexes=[
                Index.from_sql("sqlite", "CREATE INDEX ix_sqlite ON orders (tags)")
            ],
        )
        class OrderSqliteModel(BaseDatabaseModel):
            pass

        test_domain.init(traverse=False)
        written = write_index_ddl(test_domain, str(tmp_path), ["sqlite"])

        content = written[0].read_text(encoding="utf-8")
        assert "ix_sqlite" in content
        assert "ix_generic" not in content

    def test_render_index_ddl_reads_the_model_in_a_domain_context(self, test_domain):
        from protean.adapters.database.sqlalchemy import render_index_ddl

        order_cls = self._order(test_domain)

        @test_domain.database_model(
            part_of=order_cls,
            schema_name="orders",
            indexes=[
                Index.from_sql(
                    "mariadb", "CREATE FULLTEXT INDEX ft_tags ON orders (tags)"
                )
            ],
        )
        class OrderModel(BaseDatabaseModel):
            pass

        test_domain.init(traverse=False)

        statements = render_index_ddl(order_cls, "mariadb")

        assert len(statements) == 2
        assert "ix_orders_status" in statements[0]
        assert statements[1] == "CREATE FULLTEXT INDEX ft_tags ON orders (tags)"

    def test_the_mariadb_dialect_reads_the_mysql_model(self, test_domain):
        from protean.adapters.database.sqlalchemy import render_index_ddl

        order_cls = self._order(test_domain)

        @test_domain.database_model(
            part_of=order_cls,
            database_type="mysql",
            schema_name="orders",
            indexes=[
                Index.from_sql("mysql", "CREATE INDEX ix_mysql ON orders (tags)"),
                Index.from_sql("mariadb", "CREATE INDEX ix_mariadb ON orders (tags)"),
            ],
        )
        class OrderMysqlModel(BaseDatabaseModel):
            pass

        test_domain.init(traverse=False)

        statements = render_index_ddl(order_cls, "mariadb")

        # The raw index for ``mysql`` stays out: a dialect renders only the raw
        # indexes that name it, as ``create_schema`` applies them.
        assert len(statements) == 2
        assert "ix_orders_status ON orders" in statements[0]
        assert statements[1] == "CREATE INDEX ix_mariadb ON orders (tags)"

    @pytest.mark.no_test_domain
    def test_render_index_ddl_without_a_domain_context_renders_portable_only(self):
        from protean.adapters.database.sqlalchemy import render_index_ddl
        from protean.domain import Domain

        domain = Domain(name="NoContext")

        @domain.aggregate(indexes=[Index("status")])
        class Order(BaseAggregate):
            status = String(max_length=32)

        @domain.database_model(
            part_of=Order,
            indexes=[Index.from_sql("postgresql", "CREATE INDEX gx ON order (status)")],
        )
        class OrderModel(BaseDatabaseModel):
            pass

        domain.init(traverse=False)

        statements = render_index_ddl(Order, "postgresql")

        assert len(statements) == 1
        assert "gx" not in statements[0]


@pytest.mark.no_test_domain
class TestApplyCommandLive:
    def test_apply_writes_sql_files(self, tmp_path, monkeypatch):
        module = tmp_path / "shop_cli_domain.py"
        shutil.copyfile(DOMAINS / "shop_cli.py", module)
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        out = tmp_path / "out"
        result = runner.invoke(
            app,
            [
                "render",
                "--indexes",
                "--domain=shop_cli_domain",
                "--dialects=postgresql,sqlite",
                f"--output={out}",
            ],
        )
        assert result.exit_code == 0, result.output
        pg = out / "schemas" / "Product" / "product.indexes.postgresql.sql"
        assert pg.exists()
        assert "CREATE INDEX ix_prod_active" in pg.read_text(encoding="utf-8")

    def test_mysql_render_reads_identity_type_off_a_pushed_context(
        self, tmp_path, monkeypatch
    ):
        """The writer pushes a context for the MySQL guard, because ``load_domain`` pushes none."""
        module = tmp_path / "keyed_cli_domain.py"
        shutil.copyfile(DOMAINS / "keyed_cli.py", module)
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        out = tmp_path / "out"
        result = runner.invoke(
            app,
            [
                "render",
                "--indexes",
                "--domain=keyed_cli_domain",
                "--dialects=mysql",
                f"--output={out}",
            ],
        )
        assert result.exit_code == 0, result.output
        ddl = out / "schemas" / "Article" / "article.indexes.mysql.sql"
        # Only an index over the identity reads ``identity_type`` for MySQL.
        assert "CREATE INDEX ix_keyed ON article (id, slug)" in ddl.read_text(
            encoding="utf-8"
        )

    def test_an_unknown_dialect_reads_as_a_usage_error(self, tmp_path, monkeypatch):
        module = tmp_path / "shop_cli_domain.py"
        shutil.copyfile(DOMAINS / "shop_cli.py", module)
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        result = runner.invoke(
            app,
            [
                "render",
                "--indexes",
                "--domain=shop_cli_domain",
                "--dialects=bogus",
                f"--output={tmp_path / 'out'}",
            ],
        )

        assert result.exit_code != 0
        # The command turns the check's IncorrectUsageError into its message.
        # Without that translation, the caller sees a traceback.
        assert "Unknown index DDL dialect 'bogus'" in result.output
        assert "Traceback" not in result.output

    def test_apply_reports_when_no_indexes(self, tmp_path, monkeypatch):
        module = tmp_path / "plain_cli_domain.py"
        shutil.copyfile(DOMAINS / "plain_cli.py", module)
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        result = runner.invoke(
            app, ["render", "--indexes", "--domain=plain_cli_domain"]
        )
        assert result.exit_code == 0, result.output
        assert "No index declarations" in result.output
