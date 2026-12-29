"""``protean upgrade`` leaves a stored name, table name or SQL index that it cannot move safely."""

import json
import os
from pathlib import Path

import pytest

from protean import upgrade_rewrite
from tests.support.upgrade_cases import Result, case, modules, run, write
from tests.support.upgrade_roles import upgrade

TREES = Path(__file__).parents[1] / "support" / "upgrade_trees"
LEFT = TREES / "model_left"
MODULES = TREES / "model_modules"
SQLITE = "[databases.default]\nprovider = 'sqlite'\ndatabase_uri = 'sqlite:///x.db'\n"


def _left(tmp_path_factory, name: str) -> Result:
    text = (LEFT / f"{name}.py").read_text()
    return run(tmp_path_factory.mktemp(name), {"shop.py": text}, SQLITE)


def _slotted(tmp_path: Path, name: str, **slots: str) -> Result:
    return run(tmp_path, {"shop.py": case(LEFT / f"{name}.py", **slots)}, SQLITE)


def _reason(remediation: str) -> str:
    assert remediation.startswith("Left unchanged: "), remediation
    return remediation.removeprefix("Left unchanged: ").split(". ")[0]


def _stored_name(result: Result, line: str, module: str = "shop.py") -> str:
    return _reason(result.at(line, module)["OLD_REFERENCED_AS"])


def _table_name(findings: list[dict[str, str]]) -> str:
    """Return the fix of the first table name that the command lists."""
    return next(
        each["remediation"]
        for each in findings
        if each["code"] == "OLD_ELEMENT_SCHEMA_NAME"
    )


class TestValueObjectUses:
    """A field can take a value object as its type in a form that the command does not read."""

    @pytest.fixture(scope="class")
    @classmethod
    def result(cls, tmp_path_factory):
        return _left(tmp_path_factory, "value_object_uses")

    @pytest.mark.parametrize(
        ("line", "use", "name"),
        [
            ("city = ", "home: Union[Address, None]", "Address"),
            ("amount = ", "price: ", "Price"),
            ("grams = ", "weight = ", "Weight"),
            ("metres = ", "height: object", "Height"),
            ("width = ", "SIZES.append(", "Size"),
        ],
    )
    def test_the_stored_name_stays(self, result, line, use, name):
        number = next(
            number
            for number, text in enumerate(result.before["shop.py"].splitlines(), 1)
            if text.strip().startswith(use)
        )
        assert result.exit_code == 1
        assert _stored_name(result, line) == (
            f"`shop.py:{number}` uses `{name}`, and the source does not settle whether "
            "a field takes its type from there"
        )

    @pytest.mark.parametrize(
        ("line", "expression", "name"),
        [
            ("shade = ", "COLOUR", "Colour"),
            ("corners = ", "KINDS['shape']", "Shape"),
        ],
    )
    def test_the_walk_reads_text_and_changed_containers(
        self, result, line, expression, name
    ):
        assert _stored_name(result, line) == (
            f"a field takes its type from `{expression}`, which can be `{name}`, and "
            "the source does not settle it"
        )

    def test_only_the_field_of_the_aggregate_moves(self, result):
        assert result.has('name = sa.Column("full_name")')
        assert result.after["shop.py"].count("sa.Column(") == 1


class TestResolutionOrder:
    """Python can take a field from another class than the one the command reads."""

    @pytest.mark.parametrize(
        ("line", "reason"),
        [
            (
                'label = String(referenced_as="first_label")',
                "`Both` takes `label` from more than one class",
            ),
            (
                'label = String(referenced_as="second_label")',
                "`Both` takes `label` from more than one class",
            ),
            (
                'title = String(referenced_as="old_title")',
                "`Twice` declares `title` more than once",
            ),
            ("city = ", "`Employee` takes `home` from more than one class"),
        ],
    )
    def test_the_stored_name_stays(self, tmp_path_factory, line, reason):
        result = _left(tmp_path_factory, "resolution_order")

        assert result.exit_code == 1
        assert _stored_name(result, line) == reason
        assert "DatabaseModel" not in result.after["shop.py"]


class TestModelAttributes:
    """A model attribute cannot rename one field when it also means something else."""

    @pytest.mark.parametrize(
        ("line", "reason"),
        [
            (
                "element_type = ",
                "`element_type` is an attribute of every database model",
            ),
            (
                "stored_names = ",
                "`stored_names` is an attribute of every database model",
            ),
            (
                "city = ",
                "two fields of `Customer` have the model attribute `home_city`",
            ),
            (
                "b_name = ",
                "two fields of `Supplier` have the model attribute `a_b_name`",
            ),
            (
                'name = String(referenced_as="office_name")',
                "two fields of `Supplier` have the model attribute `a_b_name`",
            ),
        ],
    )
    def test_the_stored_name_stays(self, tmp_path_factory, line, reason):
        result = _left(tmp_path_factory, "attributes")

        assert result.exit_code == 1
        assert _stored_name(result, line) == reason
        assert result.has('metadata = sa.Column("part_metadata")')


class TestModelsOfUnsettledElements:
    """A model whose element or registration the source does not settle stops the move."""

    @pytest.mark.parametrize(
        ("line", "model", "element"),
        [
            ("customer = ", "BuyerModel", "Customer"),
            ("supplier = ", "SellerModel", "Supplier"),
            ("agent = ", "AgentModel", "Agent"),
        ],
    )
    def test_the_stored_name_stays(self, tmp_path_factory, line, model, element):
        result = _left(tmp_path_factory, "part_of_models")

        assert result.exit_code == 1
        assert _stored_name(result, line) == (
            f"the source does not settle whether the model `{model}` belongs to "
            f"`{element}`"
        )

    def test_the_table_name_stays_and_another_element_moves(self, tmp_path_factory):
        result = _left(tmp_path_factory, "part_of_models")

        found = result.at('class Customer(Aggregate, schema_name="customers")')
        assert _reason(found["OLD_ELEMENT_SCHEMA_NAME"]) == (
            "the source does not settle whether the model `BuyerModel` belongs to "
            "`Customer`"
        )
        assert result.has('free = sa.Column("free_name")')

    def test_a_part_of_that_leads_to_no_class_stops_every_element(
        self, tmp_path_factory
    ):
        result = _left(tmp_path_factory, "part_of_nothing")

        assert result.exit_code == 1
        assert _stored_name(result, "customer = ") == (
            "the source does not settle whether the model `AnyModel` belongs to "
            "`Customer`"
        )

    @pytest.mark.parametrize(
        ("line", "model"),
        [
            ("customer = ", "CustomerSqliteModel"),
            ("supplier = ", "SupplierSqliteModel"),
        ],
    )
    def test_a_model_that_may_never_register_takes_no_name(
        self, tmp_path_factory, line, model
    ):
        result = _left(tmp_path_factory, "unregistered")

        assert result.exit_code == 1
        assert _stored_name(result, line) == (
            "the source does not settle whether the application registers the model "
            f"`{model}`"
        )
        assert "Column(" not in result.after["shop.py"]


class TestRawIndexEntries:
    """A raw index that another name holds is listed and stays."""

    @pytest.fixture(scope="class")
    @classmethod
    def result(cls, tmp_path_factory):
        return _left(tmp_path_factory, "raw_entries")

    @pytest.mark.parametrize(
        ("line", "reason"),
        [
            (
                "class One(Aggregate, indexes=[ONE]):",
                "the entry is not an `Index.from_sql(...)` call",
            ),
            (
                "indexes=[*RAW],",
                (
                    "the value of `indexes` is not a list or tuple literal, or unpacks "
                    "another list"
                ),
            ),
            (
                'raw("sqlite", "CREATE INDEX called',
                "the entry is not an `Index.from_sql(...)` call",
            ),
            ("build(),", "the entry is not an `Index.from_sql(...)` call"),
            (
                "ONE if RAW else EMAIL,",
                "the entry is not an `Index.from_sql(...)` call",
            ),
        ],
    )
    def test_the_entry_is_listed(self, result, line, reason):
        assert result.exit_code == 1
        assert _reason(result.at(line)["OLD_ELEMENT_RAW_INDEX"]) == reason

    @pytest.mark.parametrize(
        "line", ["EMAIL,", "class Portable(", "class Spread("], ids=str
    )
    def test_a_portable_index_is_not_listed(self, result, line):
        assert "OLD_ELEMENT_RAW_INDEX" not in result.at(line)


class TestForeignFromSql:
    """A ``from_sql`` that is not the one of Protean's ``Index`` never moves."""

    @pytest.fixture(scope="class")
    @classmethod
    def result(cls, tmp_path_factory):
        return _left(tmp_path_factory, "foreign_index")

    def test_the_entry_stays_on_the_element(self, result):
        line = 'class Customer(Aggregate, indexes=[Other.from_sql("sqlite", "email")]):'

        assert result.exit_code == 1
        assert result.has(line)
        assert _reason(result.at(line)["OLD_ELEMENT_RAW_INDEX"]) == (
            "the entry is not an `Index.from_sql(...)` call"
        )
        assert "CustomerModel" not in result.after["shop.py"]

    def test_the_entry_of_an_untyped_model_is_not_copied(self, result):
        assert _stored_name(result, "name = ") == (
            "the source does not settle the `indexes` of `SupplierModel`"
        )
        assert "SupplierSqliteModel" not in result.after["shop.py"]

    def test_an_index_that_the_module_binds_again_stays(self, tmp_path):
        text = (LEFT / "index_order.py").read_text()
        rebound = text.replace("d = Domain()\n", "d = Domain()\nIndex = object()\n")

        result = run(tmp_path, {"shop.py": rebound}, SQLITE)

        assert result.exit_code == 1
        assert _reason(result.at("indexes=[")["OLD_ELEMENT_RAW_INDEX"]) == (
            "the entry is not an `Index.from_sql(...)` call"
        )


class TestNamedRawIndexes:
    """A name can hold a raw index, on an element or on its database model."""

    @pytest.fixture(scope="class")
    @classmethod
    def result(cls, tmp_path_factory):
        return _left(tmp_path_factory, "named_raw")

    @pytest.mark.parametrize("line", ["customer = ", "name = ", "buyer = "])
    def test_a_string_that_the_index_can_name_keeps_its_form(self, result, line):
        assert result.exit_code == 1
        assert result.left(line).startswith(
            "Left unchanged: add `field(max_length=..., unique=True)`"
        )

    def test_a_string_that_the_index_does_not_name_moves(self, result):
        assert result.has("phone: str | None = None")
        assert result.has('phone = sa.Column("agent_name")')


class TestReboundImports:
    """A name that the module binds again after its import can stand for something else."""

    @pytest.mark.parametrize(
        ("rebinding", "name", "library"),
        [
            ('sa = "unused"', "sa", "SQLAlchemy"),
            ("def use():\n    global sa\n    sa = None", "sa", "SQLAlchemy"),
            ("DatabaseModel = object", "DatabaseModel", "Protean's"),
        ],
    )
    def test_the_stored_name_stays(self, tmp_path, rebinding, name, library):
        result = _slotted(tmp_path, "rebound_import", rebinding=rebinding)

        assert result.exit_code == 1
        assert _stored_name(result, "name = ") == (
            f"the module binds `{name}` to something other than {library}"
        )
        assert "CustomerSqliteModel" not in result.after["shop.py"]

    @pytest.mark.parametrize(
        "rebinding",
        ["def use():\n    sa = None\n    return sa", "import sqlalchemy as sa"],
    )
    def test_a_name_that_still_means_sqlalchemy_moves(self, tmp_path, rebinding):
        result = _slotted(tmp_path, "rebound_import", rebinding=rebinding)

        assert result.has('name = sa.Column("full_name")')

    def test_a_plain_import_with_a_submodule_moves(self, tmp_path):
        text = case(LEFT / "rebound_import.py", rebinding="import sqlalchemy.orm")
        text = text.replace("import sqlalchemy as sa", "import sqlalchemy")

        result = run(tmp_path, {"shop.py": text}, SQLITE)

        assert result.has('name = sqlalchemy.Column("full_name")')


class TestChangedEntries:
    """An entry moves as text only when the model header reads the values that the element read."""

    NAMED = 'Index.from_sql("sqlite", DDL),'
    KEYED = 'Index.from_sql("sqlite", SQL["a"]),'

    @pytest.mark.parametrize(
        ("between", "function", "stays"),
        [
            ('DDL = "CREATE INDEX z ON customer (email)"', "", [NAMED]),
            ('DDL += " WHERE 1"', "", [NAMED]),
            ("reset()", 'def reset():\n    global DDL\n    DDL = ""', [NAMED]),
            ('SQL["a"] = ""', "", [KEYED]),
            ("SQL.clear()", "", [KEYED]),
            ("Index = Index", "", [NAMED, KEYED]),
            ("print(DDL)", "", []),
        ],
    )
    def test_the_entry_whose_value_can_change_stays(
        self, tmp_path, between, function, stays
    ):
        result = _slotted(tmp_path, "changed_entry", between=between, function=function)

        left = [
            line
            for line in (self.NAMED, self.KEYED)
            if "Left unchanged" in result.at(line)["OLD_ELEMENT_RAW_INDEX"]
        ]
        assert left == stays
        assert result.exit_code == bool(stays)
        head, model = result.after["shop.py"].split("class CustomerSqliteModel(")
        for line in (self.NAMED, self.KEYED):
            entry = line.removesuffix(",")
            assert (entry in head, entry in model) == (line in stays, line not in stays)

    def test_a_name_that_a_function_binds_again_keeps_its_entry(self, tmp_path_factory):
        result = _left(tmp_path_factory, "changed_local")

        assert result.exit_code == 1
        assert result.has('Index.from_sql("sqlite", ddl),')
        assert result.has('indexes=[Index.from_sql("sqlite", kept)],')


class TestImportPosition:
    @pytest.mark.parametrize(
        ("name", "reason"),
        [
            ("late_sa", "the module imports `sa` below the place of the model"),
            (
                "late_model",
                "the module imports `DatabaseModel` below the place of the model",
            ),
            ("block_sa", "the module imports `sa` inside a block"),
        ],
    )
    def test_the_stored_name_stays(self, tmp_path_factory, name, reason):
        result = _left(tmp_path_factory, name)

        assert result.exit_code == 1
        assert _stored_name(result, "name = ") == reason
        assert "CustomerSqliteModel" not in result.after["shop.py"]


class TestConfigInCode:
    """A statement that can change the provider of a domain leaves its adapter unknown."""

    def test_an_assignment_in_the_domain_file(self, tmp_path_factory):
        result = _left(tmp_path_factory, "config_write")

        assert result.exit_code == 1
        assert _stored_name(result, "name = ") == (
            "`shop.py:6` changes the config of `d`"
        )

    def test_an_assignment_in_a_fixture_that_imports_the_domain(self, tmp_path):
        result = run(tmp_path, modules(TREES / "model_config"), SQLITE)

        assert result.exit_code == 1
        assert _stored_name(result, "name = ") == (
            "`conftest.py:8` changes the config of `d`"
        )


def test_a_field_left_for_its_index_stays_on_a_second_run(tmp_path):
    root = tmp_path / "project"
    text = (LEFT / "index_order.py").read_text()
    write(root, {"shop.py": text}, SQLITE)

    first = upgrade(root)
    moved = (root / "shop.py").read_text()
    second = upgrade(root)

    assert "class CustomerModel(" in moved
    assert 'name = String(referenced_as="full_name")' in moved
    assert (first.exit_code, second.exit_code) == (1, 1)
    assert (root / "shop.py").read_text() == moved


class TestOtherFiles:
    """The element that stores a value object field is not in the source that the command read."""

    def test_the_fix_names_the_folder_read(self, tmp_path):
        files = modules(TREES / "model_folders" / "addresses")

        result = run(tmp_path, files, SQLITE)

        found = result.at("city = ", "addresses.py")["OLD_REFERENCED_AS"]
        assert found == (
            "Remove `referenced_as`. The option stored nothing on this field. No "
            f"aggregate, entity or projection in `{tmp_path.resolve() / 'project'}` "
            "holds `Address` in a field of its own."
        )

    def test_a_file_that_does_not_parse_keeps_the_stored_name(self, tmp_path):
        files = {
            path: text
            for folder in ("addresses", "customers")
            for path, text in modules(TREES / "model_folders" / folder).items()
        }
        files["shop.py"] += "class Broken(\n"

        result = run(tmp_path, files, SQLITE)

        assert result.exit_code == 1
        assert _stored_name(result, "city = ", "addresses.py") == (
            "the command cannot read `shop.py`, which can use `Address`"
        )
        assert result.has('city = String(referenced_as="town")', "addresses.py")

    def test_a_file_that_does_not_parse_keeps_the_table_name(self, tmp_path):
        files = {
            "shop.py": (
                TREES / "model_rewrites" / "schema_name" / "old.py"
            ).read_text(),
            "models.py": "class CustomerModel(DatabaseModel, part_of=Customer:\n",
        }

        result = run(tmp_path, files, SQLITE)

        assert result.exit_code == 1
        assert _reason(_table_name(result.findings)) == (
            "the command cannot read `models.py`, which can use `Customer`"
        )
        assert "class CustomerModel(" not in result.after["shop.py"]


@pytest.mark.skipif(
    hasattr(os, "geteuid") and os.geteuid() == 0, reason="root reads any folder"
)
class TestUnreadableFolder:
    """A folder that the command cannot list can hold a use of a class or a database model."""

    @pytest.fixture
    def locked(self, tmp_path):
        root = tmp_path / "project"
        folders = TREES / "model_folders"
        files = {
            f"src/{path}": text
            for name in ("addresses", "customers")
            for path, text in modules(folders / name).items()
        }
        schema_name = TREES / "model_rewrites" / "schema_name" / "old.py"
        files["crm/shop.py"] = schema_name.read_text()
        write(root, files, SQLITE)
        folder = root / "locked"
        folder.mkdir()
        folder.chmod(0)
        yield folder
        folder.chmod(0o755)

    @pytest.mark.parametrize("target", [".", "src"])
    def test_the_stored_name_stays(self, locked, target):
        root = locked.parent

        check = upgrade("--check", root / target, "--format", "json")
        result = upgrade(root / target)

        [remediation] = [
            each["remediation"]
            for each in json.loads(check.stdout)
            if each["code"] == "OLD_REFERENCED_AS"
        ]
        assert _reason(remediation) == (
            "the command cannot read `locked`, which can use `Address`"
        )
        assert result.exit_code == 1
        text = (root / "src" / "addresses.py").read_text()
        assert 'city = String(referenced_as="town")' in text
        assert "DatabaseModel" not in (root / "src" / "shop.py").read_text()

    @pytest.mark.parametrize("target", [".", "crm"])
    def test_the_table_name_stays(self, locked, target):
        root = locked.parent

        check = upgrade("--check", root / target, "--format", "json")
        result = upgrade(root / target)

        assert _reason(_table_name(json.loads(check.stdout))) == (
            "the command cannot read `locked`, which can use `Customer`"
        )
        assert result.exit_code == 1
        assert "class CustomerModel(" not in (root / "crm" / "shop.py").read_text()


class TestFailedWrite:
    """The command writes every changed file or none."""

    @pytest.fixture
    def root(self, tmp_path):
        root = tmp_path / "project"
        files = modules(MODULES)
        write(root, files, SQLITE)
        return root

    @pytest.mark.skipif(
        hasattr(os, "geteuid") and os.geteuid() == 0, reason="root writes any file"
    )
    def test_a_read_only_file_stops_every_write(self, root):
        before = modules(root)
        path = root / "shop" / "models.py"
        path.chmod(0o444)

        result = upgrade(root)

        path.chmod(0o644)
        assert result.exit_code == 2
        assert "Traceback" not in result.output
        assert modules(root) == before

    def test_a_file_that_cannot_encode_its_new_text_stops_every_write(self, root):
        # The attribute of the model is an identifier, which takes no escape.
        addresses = root / "shop" / "addresses.py"
        addresses.write_text(addresses.read_text().replace("street", "\u6f22"))
        models = root / "shop" / "models.py"
        models.write_text(f"# coding: latin-1\n{models.read_text()}")
        before = modules(root)

        result = upgrade(root)

        assert result.exit_code == 2
        message = " ".join(result.stderr.split())
        assert "models.py" in message
        assert "codec can't encode" in message
        assert "Traceback" not in result.output
        assert modules(root) == before

    @pytest.mark.parametrize("restored", [True, False])
    def test_a_write_that_fails_restores_the_files_before_it(
        self, root, monkeypatch, restored
    ):
        before = modules(root)
        results = upgrade_rewrite.scan(root)
        changed = [result.path for result in results if result.changed]
        write_source = upgrade_rewrite.write_source

        def fail_on_last(source, text):
            write_source(source, text)
            if source.path == changed[-1]:
                if not restored:
                    changed[0].unlink()
                    changed[0].mkdir()
                raise OSError(28, "No space left on device")

        monkeypatch.setattr(upgrade_rewrite, "write_source", fail_on_last)

        with pytest.raises(upgrade_rewrite.WriteError) as raised:
            upgrade_rewrite.write(results)

        message = str(raised.value)
        assert len(changed) > 1
        assert "No space left on device" in message
        if restored:
            assert message.endswith("The project keeps its old text.")
            assert modules(root) == before
        else:
            assert changed[0].name in message.rpartition("again: ")[2]
