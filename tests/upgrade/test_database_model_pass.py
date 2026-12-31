"""``protean upgrade`` moves stored names, table names and SQL indexes to database models."""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from protean import upgrade_rewrite
from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.imports import ImportChanges
from protean.upgrade_rewrite.model_plan import ELASTICSEARCH_FIELDS
from protean.upgrade_rewrite.source import Edit
from tests.support.upgrade_cases import Result, modules, python, run, write
from tests.support.upgrade_roles import upgrade

TREES = Path(__file__).parents[1] / "support" / "upgrade_trees"
REWRITES = TREES / "model_rewrites"
LEFT = TREES / "model_left"
MODULES = TREES / "model_modules"
ELSEWHERE = TREES / "model_elsewhere"
STORED = TREES / "stored_names"

# The database URI of each adapter. ``_init(connect=False)`` never opens it.
URIS = {
    "elasticsearch": '{"hosts": ["localhost"]}',
    "memory": "memory://",
    "mssql": "mssql+pyodbc://u:p@localhost/x?driver=ODBC+Driver+18+for+SQL+Server",
    "mysql": "mysql+pymysql://u:p@localhost/x",
    "postgresql": "postgresql://u:p@localhost/x",
    "sqlite": "sqlite:///x.db",
}
# The adapter of each rewrite case, for the ones that need another than sqlite.
ADAPTERS = {
    "every_dialect": "memory",
    "mariadb": "mysql",
    "mariadb_model_index": "mysql",
    "mixed_indexes": "memory",
    "models_by_type": "postgresql",
    "postgresql_index": "postgresql",
    "schema_name": "memory",
}
# ``raises`` stops at import, ``registered`` builds its domain in a test function and
# ``two_domains`` keeps two domains in one folder.
INITIALIZED = sorted(
    path.name
    for path in REWRITES.iterdir()
    if path.name not in {"raises", "registered", "two_domains"}
)
ON_BOTH_SIDES = [
    pytest.param("memory", "text"),
    pytest.param("sqlite", "sql"),
    pytest.param("elasticsearch", "text", marks=pytest.mark.elasticsearch),
    pytest.param("postgresql", "sql", marks=pytest.mark.postgresql),
    pytest.param("mssql", "sql", marks=pytest.mark.mssql),
    pytest.param("mysql", "sql", marks=pytest.mark.mysql),
]


def _config(adapter: str) -> str:
    return (
        f"[databases.default]\nprovider = '{adapter}'\n"
        f"database_uri = '{URIS.get(adapter, 'x://')}'\n"
    )


def _case(tmp_path: Path, name: str, adapter: str = "") -> Result:
    config = _config(adapter or ADAPTERS.get(name, "sqlite"))
    text = (REWRITES / name / "old.py").read_text()
    return run(tmp_path, {"shop.py": text}, config)


def _left(tmp_path: Path, name: str, adapter: str = "sqlite") -> Result:
    text = (LEFT / f"{name}.py").read_text()
    return run(tmp_path, {"shop.py": text}, _config(adapter))


def _reason(remediation: str) -> str:
    assert remediation.startswith("Left unchanged: "), remediation
    return remediation.removeprefix("Left unchanged: ").split(". ")[0]


def _tree(tmp_path: Path, adapter: str | None) -> Path:
    root = tmp_path / "tree"
    shutil.copytree(STORED / "old", root)
    (root / "pyproject.toml").touch()
    if adapter is not None:
        (root / "domain.toml").write_text(_config(adapter))
    return root


def _storage(tree: Path, target: str, *options: str) -> dict[str, dict[str, object]]:
    printed = python("stored_names.py", tree, target, *options)
    return json.loads(printed.splitlines()[-1])


def _recorded(form: str) -> dict[str, dict[str, object]]:
    """Return the storage of the old tree, from a release that accepts ``referenced_as``."""
    return json.loads((STORED / f"stored_{form}.json").read_text())


def _table(adapter: str, form: str) -> dict[str, str]:
    """Return the expected modules of ``form``, written for ``adapter``."""
    base = {"sql": "sqlite", "text": "memory"}[form]
    return {
        name: "\n".join(
            _wrapped(line)
            for line in text.replace(base.capitalize(), adapter.capitalize())
            .replace(f'"{base}"', f'"{adapter}"')
            .split("\n")
        )
        for name, text in modules(STORED / form).items()
    }


def _wrapped(line: str) -> str:
    """Return ``line`` with one option on each line when a class header is too long."""
    if not line.startswith("class ") or len(line) <= 88:
        return line
    name, _, options = line.removesuffix("):").partition("(")
    rows = "".join(f"    {option},\n" for option in options.split(", "))
    return f"{name}(\n{rows}):"


class TestRewrites:
    @pytest.mark.parametrize("name", sorted(path.name for path in REWRITES.iterdir()))
    def test_the_module_reads_as_expected(self, tmp_path, name):
        result = _case(tmp_path, name)

        assert result.after["shop.py"] == (REWRITES / name / "expected.py").read_text()
        assert result.exit_code == 0, result.output
        assert result.output.splitlines()[-1] == (
            "1 file(s) rewritten, 0 form(s) left unchanged"
        )

    @pytest.mark.parametrize("name", sorted(path.name for path in REWRITES.iterdir()))
    def test_a_second_run_changes_no_file(self, tmp_path, name):
        root = tmp_path / "project"
        expected = (REWRITES / name / "expected.py").read_text()
        write(root, {"shop.py": expected}, _config(ADAPTERS.get(name, "sqlite")))

        again = upgrade(root)

        assert again.exit_code == 0, again.stdout
        assert again.stdout.splitlines()[-1] == (
            "0 file(s) rewritten, 0 form(s) left unchanged"
        )
        assert (root / "shop.py").read_text() == expected

    @pytest.mark.parametrize("name", INITIALIZED)
    def test_the_rewritten_domain_initializes(self, tmp_path, name):
        root = tmp_path / "project"
        expected = (REWRITES / name / "expected.py").read_text()
        write(root, {"shop.py": expected}, _config("sqlite"))

        storage = _storage(root, "shop:d")

        assert storage == json.loads((REWRITES / name / "stored.json").read_text())

    @pytest.mark.parametrize(
        ("domain", "element", "stored"),
        [("first", "Customer", "full_name"), ("second", "Supplier", "company")],
    )
    def test_each_model_belongs_to_the_domain_of_its_element(
        self, tmp_path, domain, element, stored
    ):
        root = tmp_path / "project"
        expected = (REWRITES / "two_domains" / "expected.py").read_text()
        write(root, {"shop.py": expected}, _config("sqlite"))

        storage = _storage(root, f"shop:{domain}", "no-traverse")

        assert list(storage) == [element]
        assert storage[element]["names"]["name"] == stored

    def test_a_domain_built_in_a_function_registers_the_models(self, tmp_path):
        path = tmp_path / "test_expected.py"
        shutil.copy(REWRITES / "registered" / "expected.py", path)

        done = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-p",
                "no:randomly",
                str(path),
                "--rootdir",
                str(tmp_path),
            ],
            capture_output=True,
            text=True,
            cwd=tmp_path,
            check=False,
        )

        assert "1 passed" in done.stdout, done.stdout

    def test_a_line_break_keeps_its_style(self, tmp_path):
        root = tmp_path / "project"
        old = (REWRITES / "schema_and_rename" / "old.py").read_text().rstrip("\n")
        expected = (REWRITES / "schema_and_rename" / "expected.py").read_text()
        write(root, {}, _config("sqlite"))
        (root / "shop.py").write_bytes(old.replace("\n", "\r\n").encode())

        result = upgrade(root)

        assert result.exit_code == 0, result.stdout
        assert (root / "shop.py").read_bytes() == expected.replace(
            "\n", "\r\n"
        ).encode()

    @pytest.mark.parametrize(
        ("adapter", "word", "value"),
        [
            ("memory", "Memory", '"full_name"'),
            ("elasticsearch", "Elasticsearch", '"full_name"'),
            ("sqlite", "Sqlite", 'sa.Column("full_name")'),
            ("postgresql", "Postgresql", 'sa.Column("full_name")'),
            ("mssql", "Mssql", 'sa.Column("full_name")'),
            ("mysql", "Mysql", 'sa.Column("full_name")'),
        ],
    )
    def test_the_adapter_picks_the_rename_form(self, tmp_path, adapter, word, value):
        result = _case(tmp_path, "scalar", adapter)

        text = result.after["shop.py"]
        assert result.exit_code == 0, result.output
        assert f"class Customer{word}Model(" in text
        assert f'database_type="{adapter}"' in text
        assert result.has(f"name = {value}")
        assert result.has("import sqlalchemy as sa") is ("sa.Column" in value)

    def test_no_config_file_means_memory(self, tmp_path):
        text = (REWRITES / "scalar" / "old.py").read_text()

        result = run(tmp_path, {"shop.py": text})

        assert result.exit_code == 0, result.output
        assert "class CustomerMemoryModel(" in result.after["shop.py"]
        assert result.has('name = "full_name"')


class TestFixTexts:
    def test_a_rename_names_the_model_that_takes_it(self, tmp_path):
        result = _case(tmp_path, "scalar")

        found = result.at("name = String(")
        assert found["OLD_REFERENCED_AS"] == (
            'Write `name = sa.Column("full_name")` in `CustomerSqliteModel`. '
            "Then remove `referenced_as`."
        )

    def test_a_table_name_lists_each_model(self, tmp_path):
        result = _case(tmp_path, "schema_and_rename")

        found = result.at("@d.aggregate(")
        assert found["OLD_ELEMENT_SCHEMA_NAME"] == (
            'Write `schema_name="crm_customers"` in `CustomerModel` and '
            "`CustomerSqliteModel`. Then remove it from `Customer`."
        )

    def test_each_raw_index_is_listed_once(self, tmp_path):
        result = _case(tmp_path, "every_dialect")

        found = [
            entry["element"].rpartition(":")[2]
            for entry in result.findings
            if entry["code"] == "OLD_ELEMENT_RAW_INDEX"
        ]
        lines = [
            str(number)
            for number, text in enumerate(result.before["shop.py"].splitlines(), 1)
            if "Index.from_sql(" in text
        ]
        assert len(lines) == 5
        assert found == lines
        fix = result.at('Index.from_sql("sqlite"')["OLD_ELEMENT_RAW_INDEX"]
        assert fix == (
            'Write `indexes=[Index.from_sql("sqlite", '
            '"CREATE INDEX a ON customer (email)")]` in `CustomerModel`. '
            "Then remove it from `Customer`."
        )

    @pytest.mark.parametrize(
        "line",
        [
            "label = String(",
            "amount = String(",
            "home = ValueObject(",
            "aliases = List(",
        ],
    )
    def test_an_option_that_stored_nothing_goes_away(self, tmp_path, line):
        result = _case(tmp_path, "unstored")

        assert result.at(line)["OLD_REFERENCED_AS"].startswith(
            "Remove `referenced_as`. The option stored nothing on this field."
        )
        assert "DatabaseModel" not in result.after["shop.py"]

    def test_command_and_event_fields_lose_the_option(self, tmp_path):
        result = _case(tmp_path, "unstored")

        fixes = [
            entry["remediation"]
            for entry in result.findings
            if entry["code"] == "OLD_REFERENCED_AS"
        ]
        assert len(fixes) == result.before["shop.py"].count("referenced_as=")
        stored_nothing = (
            "Remove `referenced_as`. The option stored nothing on this field."
        )
        assert all(fix.startswith(stored_nothing) for fix in fixes)

    def test_a_value_object_that_no_element_holds_names_the_folder_read(self, tmp_path):
        result = _case(tmp_path, "unstored")

        assert result.at("label = String(")["OLD_REFERENCED_AS"] == (
            "Remove `referenced_as`. The option stored nothing on this field. No "
            f"aggregate, entity or projection in `{tmp_path.resolve() / 'project'}` "
            "holds `Tag` in a field of its own."
        )

    def test_the_default_stored_name_needs_no_model(self, tmp_path):
        result = _case(tmp_path, "same_name")

        for line in ("city = String(", "name = String("):
            assert result.at(line)["OLD_REFERENCED_AS"] == (
                "Remove `referenced_as`. The field has this stored name by default."
            )


class TestStoredNames:
    @pytest.mark.parametrize(("adapter", "form"), ON_BOTH_SIDES)
    def test_each_element_keeps_its_stored_names(self, tmp_path, adapter, form):
        tree = _tree(tmp_path, adapter)
        before = _recorded(form)

        result = upgrade(tree)

        assert result.exit_code == 0, result.stdout
        after = _storage(tree, "shop.domain:shop")
        assert before["Customer"]["names"]["name"] == "full_name"
        assert before["Customer"]["names"]["tags"] == "labels"
        assert before["Customer"]["names"]["meta"] == "extra"
        assert before["Supplier"]["names"]["shipping_address__city"] == "locality"
        assert before["Agent"]["names"]["note"] == "remark"
        assert before["CustomerReport"]["names"]["address__city"] == "town"
        assert _by_field(after) == _by_field(before)
        assert modules(tree) == _table(adapter, form)

    @pytest.mark.sqlite
    def test_the_table_keeps_the_columns_of_a_list_and_a_dict(self, tmp_path):
        root = tmp_path / "project"
        old = (REWRITES / "collections" / "old.py").read_text()
        config = _config("sqlite").replace("x.db", str(tmp_path / "x.db"))
        write(root, {"shop.py": old}, config)

        result = upgrade(root)

        assert result.exit_code == 0, result.stdout
        printed = python("table_columns.py", root, "shop:d", "Customer")
        columns = json.loads(printed.splitlines()[-1])
        assert {"labels", "extra", "branches", "street_lines"} <= set(columns)
        assert not {"tags", "meta", "offices", "home_lines"} & set(columns)

    def test_a_domain_with_no_databases_keeps_its_stored_names(self, tmp_path):
        tree = _tree(tmp_path, None)
        before = _recorded("text")

        result = upgrade(tree)

        assert result.exit_code == 0, result.stdout
        assert before["Customer"]["names"]["name"] == "full_name"
        after = _storage(tree, "shop.domain:shop")
        assert _by_field(after) == _by_field(before)
        assert modules(tree) == modules(STORED / "text")

    def test_an_embedded_name_goes_to_the_element_that_imports_it(self, tmp_path):
        tree = _tree(tmp_path, "sqlite")

        upgrade(tree)

        customers = (tree / "shop" / "customers.py").read_text()
        suppliers = (tree / "shop" / "suppliers.py").read_text()
        assert 'shipping_address_city = sa.Column("town")' in customers
        assert 'shipping_address_city = sa.Column("locality")' in suppliers
        assert "town" not in suppliers

    def test_check_lists_the_same_sites_and_writes_nothing(self, tmp_path):
        tree = _tree(tmp_path, "sqlite")

        result = upgrade("--check", tree, "--format", "json")

        found = {
            entry["element"].split("/shop/")[1]
            for entry in json.loads(result.stdout)
            if entry["code"] == "OLD_REFERENCED_AS"
        }
        expected = {
            f"{path.name}:{number}"
            for path in (STORED / "old" / "shop").glob("*.py")
            for number, line in enumerate(path.read_text().splitlines(), 1)
            if "referenced_as=" in line
        }
        assert result.exit_code == 1
        assert expected
        assert found == expected
        assert modules(tree) == modules(STORED / "old")


def _by_field(storage: dict[str, dict]) -> dict[str, dict]:
    """Return the storage of each element without the key of the link to ``Customer``.

    The key ends in the name that the link gives the identifier. That name is the
    stored one only while the field sets ``referenced_as``.
    """
    contact = storage["Contact"]["names"]
    links = [key for key in contact if key.startswith("customer_")]
    assert len(links) == 1
    names = {**contact, "customer": contact[links[0]]}
    del names[links[0]]
    return {
        name: {key: value for key, value in each.items() if key != "model"}
        for name, each in {
            **storage,
            "Contact": {**storage["Contact"], "names": names},
        }.items()
    }


class TestLeftFields:
    """Each field keeps its statement when a model cannot take its stored name."""

    @pytest.fixture(scope="class")
    @classmethod
    def fields(cls, tmp_path_factory):
        return _left(tmp_path_factory.mktemp("fields"), "fields")

    @pytest.mark.parametrize(
        ("line", "reason"),
        [
            ("constant = ", "the value of `referenced_as` is not a string literal"),
            (
                "buyer_id = ",
                (
                    "the command leaves the `Reference` field `buyer` of `Order`, which "
                    "reads the stored name of this identifier"
                ),
            ),
            ("mixed = ", "no element that extends `Mixin` stores this field"),
            ("maybe = ", "the source does not settle whether `Maybe` is abstract"),
            ("base = ", "no element that extends `Base` stores this field"),
            (
                "city = ",
                (
                    "a field names `Address`, and the source does not settle which class "
                    "that is"
                ),
            ),
            (
                "amount = ",
                (
                    "a call embeds `Price`, and the source does not settle which field "
                    "holds it"
                ),
            ),
            ("grams = ", "no element that extends `Parcel` stores its `weight`"),
            ("metres = ", "the source does not settle whether `Box` is abstract"),
            ("twice = ", "the module binds `Twice` more than once"),
            ("inner = ", "`Inner` is declared inside another class"),
            ("agent = ", "the source does not settle whether `Agent` is abstract"),
            (
                "cached = ",
                "`Cached` is stored in a cache, which takes no database model",
            ),
            ("dashed = ", "a model for `sqlite` refuses the stored name `-dashed`"),
            ("version = ", "a model for `sqlite` refuses the stored name `_version`"),
            ("first = ", "another field of `Shared` is stored as `same`"),
            ("second = ", "another field of `Shared` is stored as `same`"),
            ("third = ", "another field of `Shared` is stored as `plain`"),
            (
                "placed = ",
                "the `database` option of `Elsewhere` is not a string literal",
            ),
            ("orphan = ", "the source does not settle the aggregate of `Orphan`"),
            (
                "unconfigured = ",
                "the config names no provider the command can read for `reports`",
            ),
        ],
    )
    def test_the_field_is_listed_with_the_reason(self, fields, line, reason):
        assert fields.exit_code == 1
        assert _reason(fields.left(line)) == reason
        assert _reason(fields.at(line)["OLD_REFERENCED_AS"]) == reason

    def test_a_check_on_the_old_field_keeps_the_stored_name(self, fields):
        found = fields.at("email = String(unique=True")

        assert set(found) == {"OLD_FIELD_FUNCTION", "OLD_REFERENCED_AS"}
        assert _reason(found["OLD_REFERENCED_AS"]) == (
            "the command leaves this field statement"
        )
        assert fields.has('email = String(unique=True, referenced_as="email_addr")')

    def test_a_class_that_no_element_extends_is_listed(self, tmp_path):
        result = _left(tmp_path, "undeclared")

        found = result.at("name = String(")["OLD_REFERENCED_AS"]
        assert result.exit_code == 1
        assert _reason(found) == "no element that extends `Order` stores this field"
        assert result.has('name = String(max_length=10, referenced_as="nm")')

    def test_the_fix_for_a_field_that_nothing_stores(self, fields):
        assert fields.at("mixed = ")["OLD_REFERENCED_AS"].endswith(
            "Remove `referenced_as`. When an element takes this field, declare the "
            "stored name on its database model."
        )

    def test_no_model_is_written(self, fields):
        assert "DatabaseModel" not in fields.after["shop.py"]

    @pytest.mark.parametrize(
        ("line", "fix"),
        [
            ("cached = ", "Remove `referenced_as`."),
            (
                "dashed = ",
                (
                    "Rename the stored field in the database. Then write its new name in a "
                    "database model of each element that stores this field, and remove "
                    "`referenced_as`."
                ),
            ),
            (
                "constant = ",
                (
                    "Declare the stored name on a database model of each element that "
                    "stores this field, then remove `referenced_as`."
                ),
            ),
            (
                "twice = ",
                (
                    'Write `twice = sa.Column("twice_name")` in a database model for '
                    "`Twice`. Then remove `referenced_as`."
                ),
            ),
            (
                "placed = ",
                (
                    'Write `placed = sa.Column("placed_name")` (SQL databases) or '
                    '`placed = "placed_name"` (memory and Elasticsearch) in a database '
                    "model for `Elsewhere`. Then remove `referenced_as`."
                ),
            ),
        ],
    )
    def test_the_fix_can_be_done_by_hand(self, fields, line, fix):
        found = fields.at(line)["OLD_REFERENCED_AS"]
        assert found == f"Left unchanged: {_reason(found)}. {fix}"

    def test_elasticsearch_refuses_its_own_fields(self, tmp_path):
        result = _left(tmp_path, "elasticsearch", "elasticsearch")

        for line, stored in (
            ("source = ", "_source"),
            ("version = ", "entity_version"),
        ):
            assert _reason(result.left(line)) == (
                f"a model for `elasticsearch` refuses the stored name `{stored}`"
            )
        assert result.has('allowed = "_version_label"')

    @pytest.mark.elasticsearch
    def test_the_refused_names_are_the_ones_the_adapter_refuses(self):
        from protean.adapters.database.elasticsearch import _METADATA_FIELDS

        assert ELASTICSEARCH_FIELDS == _METADATA_FIELDS

    @pytest.mark.parametrize(
        ("line", "code", "reason"),
        [
            (
                "city = ",
                "OLD_REFERENCED_AS",
                "another field of `Customer` is stored as `home_city`",
            ),
            (
                '@d.aggregate(schema_name="buyers")',
                "OLD_ELEMENT_SCHEMA_NAME",
                "another new model takes the name `BuyerSqliteModel`",
            ),
        ],
    )
    def test_two_names_that_collide_stay(self, tmp_path, line, code, reason):
        result = _left(tmp_path, "collisions")

        assert result.exit_code == 1
        assert _reason(result.at(line)[code]) == reason
        assert result.after["shop.py"].count("class BuyerSqliteModel(") == 1
        assert result.has('name = sa.Column("full_name")')

    def test_a_link_to_an_unresolved_class_keeps_the_identifier(self, tmp_path):
        result = _left(tmp_path, "links")

        assert result.exit_code == 1
        assert _reason(result.left("supplier_id = ")) == (
            "the command leaves the `Reference` field `supplier` of `Order`, which "
            "reads the stored name of this identifier"
        )
        assert result.has('customer_id = sa.Column("customer_key")')

    def test_a_part_of_cycle_keeps_the_stored_name(self, tmp_path):
        result = _left(tmp_path, "links")

        for name, stored in (("First", "first_label"), ("Second", "second_label")):
            line = f'label = String(referenced_as="{stored}")'
            assert _reason(result.left(line)) == f"`part_of` of `{name}` names a cycle"

    def test_an_association_keeps_its_own_option(self, tmp_path):
        result = _left(tmp_path, "associations", "sqlite")

        found = {
            line: result.at(line)
            for line in ("order = Reference(", "lines = HasMany(", "note = HasOne(")
        }
        assert all("OLD_REFERENCED_AS" not in codes for codes in found.values())
        assert "OLD_REFERENCED_AS" in result.at("name = String(")
        assert "order_ref =" not in result.after["shop.py"]
        assert 'sa.Column("order_ref")' not in result.after["shop.py"]
        assert result.has('name = sa.Column("full_name")')

    @pytest.mark.parametrize("adapter", ["warehouse", "shop.adapters.Warehouse"])
    def test_another_adapter_keeps_every_stored_name(self, tmp_path, adapter):
        result = _case(tmp_path, "embedded_twice", adapter)

        assert result.exit_code == 1
        assert _reason(result.left("city = ")) == (
            f"the command knows no rename form for the adapter `{adapter}`"
        )
        assert "DatabaseModel" not in result.after["shop.py"]

    @pytest.mark.parametrize("line", ["tags = List(", "meta = Dict("])
    def test_another_adapter_keeps_the_name_of_a_list_or_dict(self, tmp_path, line):
        result = _case(tmp_path, "collections", "warehouse")

        assert result.exit_code == 1
        assert _reason(result.left(line)) == (
            "the command knows no rename form for the adapter `warehouse`"
        )
        assert "DatabaseModel" not in result.after["shop.py"]

    @pytest.mark.parametrize(
        ("name", "line", "reason"),
        [
            (
                "bound_sa",
                "name = ",
                "the module binds `sa` to something other than SQLAlchemy",
            ),
            (
                "shared_call",
                "name = ",
                "the call that registers `Customer` shares its line with other code",
            ),
            (
                "shared_call",
                "title = ",
                "the source does not show which domain registers `Supplier`",
            ),
        ],
    )
    def test_a_module_that_cannot_take_a_model(self, tmp_path, name, line, reason):
        result = _left(tmp_path, name)

        assert result.exit_code == 1
        assert _reason(result.left(line)) == reason
        assert "DatabaseModel" not in result.after["shop.py"]


class TestLeftModels:
    """A database model that the command cannot extend keeps the stored name on the field."""

    @pytest.fixture(scope="class")
    @classmethod
    def models(cls, tmp_path_factory):
        return _left(tmp_path_factory.mktemp("models"), "models")

    @pytest.mark.parametrize(
        ("line", "reason"),
        [
            (
                "columns = ",
                (
                    "`ColumnsModel` declares columns that a new model with a database "
                    "type would hide"
                ),
            ),
            ("table = ", "the `schema_name` of `TableModel` is not a string literal"),
            (
                "indexed = ",
                "the source does not settle the `indexes` of `IndexedModel`",
            ),
            (
                "dialect = ",
                "the source does not settle the `indexes` of `DialectModel`",
            ),
            (
                "entry = ",
                "the source does not settle the `indexes` of `EntryModel`",
            ),
            (
                "spread = ",
                "the source does not settle the `indexes` of `SpreadModel`",
            ),
            ("unpacked = ", "`UnpackedModel` unpacks its options with `**`"),
            (
                "declared = String(",
                "`DeclaredSqliteModel` already declares `declared`",
            ),
            (
                "typed = ",
                "the `database_type` of `TypedModel` is not a string literal",
            ),
            (
                "double = ",
                (
                    "`FirstModel` and `SecondModel` are both the model of `Double` for "
                    "one database type"
                ),
            ),
            (
                "lost = ",
                (
                    "the source does not settle whether the model `LostModel` belongs "
                    "to `Lost`"
                ),
            ),
            ("options = ", "`OptionsSqliteModel` unpacks its options with `**`"),
            (
                "vendor = ",
                "the command knows no rename form for the adapter `warehouse`",
            ),
            ("taken = ", "the module already binds the name `TakenSqliteModel`"),
            ("sa = ", "a field called `sa` hides SQLAlchemy in the model"),
        ],
    )
    def test_the_field_is_listed_with_the_reason(self, models, line, reason):
        assert models.exit_code == 1
        assert _reason(models.left(line)) == reason

    def test_no_model_changes(self, models):
        old, new = (
            re.findall(
                r"^class \w+Model\(.*?^    \S.*?$", text, re.MULTILINE | re.DOTALL
            )
            for text in (models.before["shop.py"], models.after["shop.py"])
        )

        assert len(old) == models.before["shop.py"].count("Model(DatabaseModel") + 2
        assert new == old


class TestLeftOptions:
    """An option stays on its element when the source does not settle it."""

    @pytest.fixture(scope="class")
    @classmethod
    def options(cls, tmp_path_factory):
        return _left(tmp_path_factory.mktemp("options"), "options")

    @pytest.mark.parametrize(
        ("line", "code", "reason"),
        [
            (
                "@d.aggregate(schema_name=TABLE_NAME)",
                "OLD_ELEMENT_SCHEMA_NAME",
                "the value of `schema_name` is not a string literal",
            ),
            (
                "constant = ",
                "OLD_REFERENCED_AS",
                "the `schema_name` of `Constant` stays, and the new model needs it",
            ),
            (
                "RAW = ",
                "OLD_ELEMENT_RAW_INDEX",
                (
                    "the value of `indexes` is not a list or tuple literal, or unpacks "
                    "another list"
                ),
            ),
            (
                'Index.from_sql("sqlite", "CREATE INDEX spread',
                "OLD_ELEMENT_RAW_INDEX",
                (
                    "the value of `indexes` is not a list or tuple literal, or unpacks "
                    "another list"
                ),
            ),
            (
                "Index.from_sql(DIALECT",
                "OLD_ELEMENT_RAW_INDEX",
                "the source does not state one of the dialects that Protean supports",
            ),
            (
                'schema_name="unpacked"',
                "OLD_ELEMENT_SCHEMA_NAME",
                "the class statement of `Unpacked` unpacks its options with `**`",
            ),
            (
                'schema_name="cached"',
                "OLD_ELEMENT_SCHEMA_NAME",
                "`Cached` is stored in a cache, which takes no database model",
            ),
            (
                'Index.from_sql("sqlite", "CREATE INDEX cached',
                "OLD_ELEMENT_RAW_INDEX",
                "`Cached` is stored in a cache, which takes no database model",
            ),
            (
                'schema_name="base"',
                "OLD_ELEMENT_SCHEMA_NAME",
                "`Base` is abstract, and a database model needs a class that is stored",
            ),
            (
                'schema_name="taken"',
                "OLD_ELEMENT_SCHEMA_NAME",
                "the module already binds the name `TakenModel`",
            ),
            (
                'Index.from_sql("sqlite", "CREATE INDEX listed',
                "OLD_ELEMENT_RAW_INDEX",
                "the `indexes` of `ListedSqliteModel` is not a list or tuple literal",
            ),
            (
                'Index.from_sql("sqlite", f"CREATE INDEX',
                "OLD_ELEMENT_RAW_INDEX",
                "the command leaves the old declaration of `Local`",
            ),
        ],
    )
    def test_the_option_is_listed_with_the_reason(self, options, line, code, reason):
        assert options.exit_code == 1
        assert _reason(options.at(line)[code]) == reason

    def test_the_options_stay_in_the_source(self, options):
        text = options.after["shop.py"]

        assert "class Constant(Aggregate, schema_name=TABLE_NAME):" in text
        assert "class Named(Aggregate, indexes=RAW):" in text
        for stated in ("unpacked", "cached", "base", "taken"):
            assert f'schema_name="{stated}"' in text
        assert text.count("Index.from_sql(") == (
            options.before["shop.py"].count("Index.from_sql(")
        )
        assert "TakenModel = None" in text

    def test_an_option_that_stored_nothing_can_go(self, options):
        fixes = {
            line: options.at(line)
            for line in ('schema_name="cached"', 'schema_name="base"')
        }
        assert fixes['schema_name="cached"']["OLD_ELEMENT_SCHEMA_NAME"].endswith(
            "Remove `schema_name` from `Cached`."
        )
        assert fixes['schema_name="base"']["OLD_ELEMENT_SCHEMA_NAME"].endswith(
            "Remove `schema_name` from `Base`."
        )
        raw = options.at('Index.from_sql("sqlite", "CREATE INDEX cached')
        assert raw["OLD_ELEMENT_RAW_INDEX"].endswith("Remove this entry from `Cached`.")

    def test_a_foreign_database_model_name_stops_the_move(self, tmp_path):
        result = _left(tmp_path, "bound_model")

        found = result.at('schema_name="crm_customers"')["OLD_ELEMENT_SCHEMA_NAME"]
        assert _reason(found) == (
            "the module binds `DatabaseModel` to something other than Protean's"
        )
        assert result.has('class Customer(Aggregate, schema_name="crm_customers"):')


class TestModules:
    """The elements, value objects and models of a project sit in different modules."""

    @pytest.fixture(scope="class")
    @classmethod
    def whole(cls, tmp_path_factory):
        return run(
            tmp_path_factory.mktemp("whole"), modules(MODULES), _config("sqlite")
        )

    def test_each_model_in_another_module_takes_the_name(self, whole):
        text = whole.after["shop/models.py"]

        assert text.count('shipping_address_street = sa.Column("road")') == 2
        assert text.count('name = sa.Column("full_name")') == 1
        assert whole.at("street = ", "shop/addresses.py")["OLD_REFERENCED_AS"] == (
            'Write `shipping_address_street = sa.Column("road")` in '
            "`CustomerSqliteModel` and `SupplierSqliteModel`. Then remove "
            "`referenced_as`."
        )

    def test_a_model_escapes_a_name_that_its_file_cannot_encode(self, tmp_path):
        files = modules(MODULES)
        files["shop/models.py"] = f"# coding: latin-1\n{files['shop/models.py']}"
        files["shop/customers.py"] = (
            files["shop/customers.py"]
            .replace('"full_name"', '"\u6f22"')
            .replace("aggregate(\n", 'aggregate(\n    schema_name="crm_\u6f22",\n')
        )

        result = run(tmp_path, files, _config("sqlite"))

        text = result.after["shop/models.py"]
        assert 'name = sa.Column("\\u6f22")' in text
        assert 'schema_name="crm_\\u6f22"' in text

    def test_a_utf8_model_keeps_the_characters_of_a_name(self, tmp_path):
        files = modules(MODULES)
        files["shop/customers.py"] = files["shop/customers.py"].replace(
            '"full_name"', '"\u6f22"'
        )

        result = run(tmp_path, files, _config("sqlite"))

        assert 'name = sa.Column("\u6f22")' in result.after["shop/models.py"]

    def test_one_taken_attribute_leaves_the_name_everywhere(self, whole):
        assert whole.exit_code == 1
        assert _reason(whole.left("city = ", "shop/addresses.py")) == (
            "`SupplierSqliteModel` already declares `shipping_address_city`"
        )
        assert not [
            text for text in whole.after.values() if 'sa.Column("town")' in text
        ]

    def test_an_entry_of_literals_moves_to_the_other_module(self, whole):
        text = whole.after["shop/models.py"]

        assert "from protean import DatabaseModel, Index" in text
        assert (
            'indexes=[Index.from_sql("sqlite", "CREATE INDEX a ON customer (email)")]'
            in text
        )

    def test_an_entry_that_reads_a_name_stays(self, whole):
        line = 'Index.from_sql("sqlite", EMAIL_INDEX),'
        found = whole.at(line, "shop/customers.py")["OLD_ELEMENT_RAW_INDEX"]

        assert _reason(found) == (
            "`CustomerSqliteModel` cannot read the names that this entry uses"
        )
        assert whole.has(line, "shop/customers.py")

    def test_a_model_outside_the_path_is_not_written(self, tmp_path):
        result = run(
            tmp_path, modules(MODULES), _config("sqlite"), only="shop/customers.py"
        )

        assert result.exit_code == 1
        assert _reason(result.left("name = ", "shop/customers.py")) == (
            "`CustomerSqliteModel` is in a file outside the path given to the command"
        )
        assert result.after["shop/models.py"] == result.before["shop/models.py"]

    def test_a_value_object_outside_the_path_adds_no_name(self, tmp_path):
        files = modules(MODULES)
        del files["shop/models.py"]

        result = run(tmp_path, files, _config("sqlite"), only="shop/customers.py")

        assert result.has('name = sa.Column("full_name")', "shop/customers.py")
        assert "shipping_address_city" not in result.after["shop/customers.py"]
        assert result.after["shop/addresses.py"] == result.before["shop/addresses.py"]


class TestOptionsInAnotherModule:
    """A ``register()`` call in another module sets the options of a class."""

    @pytest.fixture(scope="class")
    @classmethod
    def elsewhere(cls, tmp_path_factory):
        root = tmp_path_factory.mktemp("elsewhere")
        return run(root, modules(ELSEWHERE), _config("sqlite"))

    @pytest.mark.parametrize(
        ("line", "module", "code", "name"),
        [
            ("schema_name=", "registers", "OLD_ELEMENT_SCHEMA_NAME", "Customer"),
            ("indexes=", "registers", "OLD_ELEMENT_RAW_INDEX", "Customer"),
            ("title = ", "customers", "OLD_REFERENCED_AS", "SupplierSqliteModel"),
        ],
    )
    def test_the_option_is_left(self, elsewhere, line, module, code, name):
        found = elsewhere.at(line, f"shop/{module}.py")[code]

        assert elsewhere.exit_code == 1
        assert _reason(found) == f"another module sets the options of `{name}`"

    def test_no_model_is_written(self, elsewhere):
        text = elsewhere.after["shop/registers.py"]

        assert text == elsewhere.before["shop/registers.py"]
        assert "CustomerModel" not in elsewhere.after["shop/customers.py"]


class _Break:
    """Write a line that Python cannot parse at the end of one file."""

    def __init__(self, name: str) -> None:
        self.name = name

    def run(self, module: ModuleContext):
        source = module.source
        end = len(source.text)
        edits = [Edit(end, end, "(\n")] if source.path.name == self.name else []
        return edits, [], ImportChanges()


class TestFileThatWouldNotParse:
    """A file that keeps its text takes no name and gives none away."""

    @pytest.fixture
    def scan(self, tmp_path, monkeypatch):
        def scan(broken: str) -> tuple[dict[str, str | None], dict[str, list[str]]]:
            passes = [*upgrade_rewrite.PASSES, _Break(broken)]
            monkeypatch.setattr(upgrade_rewrite, "PASSES", passes)
            root = tmp_path / "project"
            write(root, modules(MODULES), _config("sqlite"))
            results = upgrade_rewrite.scan(root)
            assert results
            return (
                {result.path.name: result.rewritten for result in results},
                {
                    result.path.name: [
                        form.finding.remediation
                        for form in result.forms
                        if form.finding.code == "OLD_REFERENCED_AS"
                    ]
                    for result in results
                },
            )

        return scan

    def test_a_value_object_in_that_file_keeps_its_names(self, scan):
        rewritten, fixes = scan("addresses.py")

        assert rewritten["addresses.py"] is None
        assert [_reason(fix) for fix in fixes["addresses.py"]] == [
            "the field is in a file that the command does not write"
        ] * 2
        models = rewritten["models.py"] or ""
        assert "full_name" in models
        assert "road" not in models

    def test_a_model_in_that_file_takes_no_name(self, scan):
        rewritten, fixes = scan("models.py")

        assert rewritten["models.py"] is None
        customers = rewritten["customers.py"] or ""
        assert 'referenced_as="full_name"' in customers
        assert [_reason(fix) for fix in fixes["customers.py"]] == [
            "the rewritten file of `CustomerSqliteModel` would not compile"
        ]


class TestTreeThatHoldsProtean:
    """The scanned tree holds the source of Protean beside the application."""

    @staticmethod
    def _run(
        tmp_path: Path,
        header: str,
        indexes: str,
        *before: str,
        extra: dict[str, str] | None = None,
        protean_index: str = "",
    ) -> Result:
        """Upgrade ``shop.py`` beside Protean's source.

        ``extra`` adds modules, and ``protean_index`` adds text to Protean's ``index.py``.
        """
        package = Path(upgrade_rewrite.__file__).parents[1]
        files = {
            "src/protean/__init__.py": "from .core.index import Index\n",
            "src/protean/core/__init__.py": "",
            "src/protean/core/index.py": (
                (package / "core" / "index.py").read_text() + protean_index
            ),
            **(extra or {}),
            "shop.py": "\n".join(
                [
                    "from protean import Domain",
                    header,
                    "from protean.fields import String",
                    "",
                    'domain = Domain(name="Shop")',
                    *before,
                    "",
                    "",
                    f"@domain.aggregate(indexes={indexes})",
                    "class Order:",
                    "    status = String(max_length=20)",
                    "",
                ]
            ),
        }
        return run(tmp_path, files, _config("sqlite"))

    @staticmethod
    def _raw(result: Result) -> list[str]:
        return [
            entry["element"].rpartition("/")[2]
            for entry in result.findings
            if entry["code"] == "OLD_ELEMENT_RAW_INDEX"
        ]

    @pytest.mark.parametrize(
        ("header", "indexes", "before"),
        [
            ("from protean import Index", '[Index("status")]', []),
            ("from protean import Index as DbIndex", '[DbIndex("status")]', []),
            ("from protean.core.index import Index", '[Index("status")]', []),
            ("from protean import Index", "[STATUS]", ['STATUS = Index("status")']),
        ],
        ids=["direct", "alias", "module", "name"],
    )
    def test_a_portable_index_stays_and_is_not_listed(
        self, tmp_path, header, indexes, before
    ):
        result = self._run(tmp_path, header, indexes, *before)

        assert self._raw(result) == []
        assert result.exit_code == 0, result.output
        assert f"indexes={indexes}" in result.after["shop.py"]
        assert "status: str | None = field(" in result.after["shop.py"]

    def test_a_direct_raw_index_moves(self, tmp_path):
        call = 'Index.from_sql("sqlite", "CREATE INDEX a ON order (status)")'
        result = self._run(tmp_path, "from protean import Index", f"[{call}]")

        assert self._raw(result) == ["shop.py:8"]
        aggregate, found, model = result.after["shop.py"].partition("class OrderModel(")
        assert found, result.after["shop.py"]
        assert "class Order(Aggregate):" in aggregate
        assert f"indexes=[{call}]" in model

    @pytest.mark.parametrize(
        ("header", "indexes", "before"),
        [
            (
                "from protean import Index",
                "[RAW]",
                ['RAW = Index.from_sql("sqlite", "CREATE INDEX a ON order (status)")'],
            ),
            (
                "from protean.core.index import RawIndex",
                "[RAW]",
                [
                    (
                        'RAW = RawIndex(dialect="sqlite", '
                        'ddl="CREATE INDEX a ON order (status)")'
                    )
                ],
            ),
            (
                "from protean import Index as Portable",
                "[Index.build()]",
                [
                    "",
                    "class Index:",
                    "    @staticmethod",
                    "    def build():",
                    '        return Portable.from_sql("sqlite", "CREATE INDEX a")',
                ],
            ),
        ],
        ids=["name", "constructor", "own_class"],
    )
    def test_a_raw_index_behind_a_name_is_listed(
        self, tmp_path, header, indexes, before
    ):
        result = self._run(tmp_path, header, indexes, *before)

        assert len(self._raw(result)) == 1
        assert result.exit_code == 1
        assert f"indexes={indexes}" in result.after["shop.py"]

    def test_a_raw_index_in_the_index_file_of_the_project_is_listed(self, tmp_path):
        own_index = (
            "from protean import Index as Portable\n\n\n"
            "class Index:\n    def __new__(cls):\n"
            '        return Portable.from_sql("sqlite", "CREATE INDEX a")\n'
        )
        result = self._run(
            tmp_path,
            "from index import Index",
            "[Index()]",
            extra={"index.py": own_index},
        )

        assert self._raw(result) == ["shop.py:8"]
        assert result.exit_code == 1

    def test_a_raw_index_of_another_protean_class_is_listed(self, tmp_path):
        result = self._run(
            tmp_path,
            "from protean.core.index import RawIndexes",
            "[RawIndexes()]",
            protean_index=(
                "\n\nclass RawIndexes:\n    def __new__(cls):\n"
                '        return Index.from_sql("sqlite", "CREATE INDEX a")\n'
            ),
        )

        assert self._raw(result) == ["shop.py:8"]
        assert result.exit_code == 1


class TestModelNotes:
    """A model declaration whose meaning changes is listed and stays."""

    @pytest.fixture(scope="class")
    @classmethod
    def notes(cls, tmp_path_factory):
        text = (TREES / "model_notes.py").read_text()
        root = tmp_path_factory.mktemp("notes")
        return run(root, {"shop.py": text}, _config("memory"))

    @pytest.mark.parametrize(
        ("line", "code", "fix"),
        [
            (
                'name = "untyped_name"',
                "MODEL_RENAME_NEEDS_DATABASE_TYPE",
                (
                    "`name` renames a field, and a rename needs a database type. Set "
                    "`database_type` on `UntypedModel`. Then write "
                    '`name = sa.Column("untyped_name")` for an SQL database or '
                    '`name = "untyped_name"` for memory and Elasticsearch.'
                ),
            ),
            (
                'email = sa.Column("untyped_email"',
                "MODEL_RENAME_NEEDS_DATABASE_TYPE",
                (
                    "`email` renames a field, and a rename needs a database type. Set "
                    "`database_type` on `UntypedModel`."
                ),
            ),
            (
                'nick = orm.mapped_column("untyped_nick"',
                "MODEL_RENAME_NEEDS_DATABASE_TYPE",
                (
                    "`nick` renames a field, and a rename needs a database type. Set "
                    "`database_type` on `UntypedModel`."
                ),
            ),
            (
                "email: str = ",
                "MODEL_STRING_ATTRIBUTE_RENAMES",
                (
                    "`email` now sets the stored name of the field `email` to "
                    "`memory_email`. Delete the line when it was not meant as a rename."
                ),
            ),
            (
                'city = "search_city"',
                "MODEL_STRING_ATTRIBUTE_RENAMES",
                (
                    "`city` now sets the stored name of the field `city` to "
                    "`search_city`. Delete the line when it was not meant as a rename."
                ),
            ),
            (
                'schema_name = "agents"',
                "MODEL_RENAME_NEEDS_DATABASE_TYPE",
                (
                    "`schema_name` names no field of `Agent`, and a database model "
                    'refuses such a line. Remove the line. Write `schema_name="agents"` '
                    "in the class statement of `AgentModel` instead."
                ),
            ),
            (
                'colour = "red"',
                "MODEL_RENAME_NEEDS_DATABASE_TYPE",
                (
                    "`colour` names no field of `Agent`, and a database model refuses "
                    "such a line. Remove the line."
                ),
            ),
            (
                "class LegacyDatabase",
                "DATABASE_MODEL_CLASS_MISSING",
                (
                    "Set `database_model_class` on `LegacyDatabase` to the model class of "
                    "the adapter, such as `MemoryModel` for a class that delegates to "
                    "`MemoryDatabase`."
                ),
            ),
        ],
    )
    def test_the_line_is_listed(self, notes, line, code, fix):
        assert notes.at(line) == {code: fix}
        original = next(
            text.strip()
            for text in notes.before["shop.py"].splitlines()
            if text.strip().startswith(line)
        )
        assert notes.has(original)

    def test_the_notes_keep_the_exit_code(self, notes):
        assert notes.exit_code == 0, notes.output

    def test_no_other_line_is_listed(self, notes):
        codes = [
            entry["code"]
            for entry in notes.findings
            if entry["code"].startswith(("MODEL_", "DATABASE_MODEL_"))
        ]
        assert sorted(codes) == [
            "DATABASE_MODEL_CLASS_MISSING",
            "MODEL_RENAME_NEEDS_DATABASE_TYPE",
            "MODEL_RENAME_NEEDS_DATABASE_TYPE",
            "MODEL_RENAME_NEEDS_DATABASE_TYPE",
            "MODEL_RENAME_NEEDS_DATABASE_TYPE",
            "MODEL_RENAME_NEEDS_DATABASE_TYPE",
            "MODEL_STRING_ATTRIBUTE_RENAMES",
            "MODEL_STRING_ATTRIBUTE_RENAMES",
        ]
        assert "SupplierMemoryModel" in notes.after["shop.py"]
        assert "SupplierMemoryModel" not in notes.output
        assert "shared_" not in notes.output
