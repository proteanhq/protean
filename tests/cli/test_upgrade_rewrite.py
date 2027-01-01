"""``protean upgrade`` rewrites the decorator form as the class form.

Each test copies a tree from ``tests/support/upgrade_trees`` into ``tmp_path``
and runs the command on the copy.
"""

import ast
import json
import os
import runpy
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from protean import Aggregate, Domain
from protean.cli import app
from protean.upgrade_rewrite import _check_compiles, scan
from protean.upgrade_rewrite.class_form import _binds
from protean.upgrade_rewrite.imports import ImportChanges, import_edits
from protean.upgrade_rewrite.project import module_domains
from protean.upgrade_rewrite.source import Edit, SourceFile

runner = CliRunner()

TREES = Path(__file__).parents[1] / "support" / "upgrade_trees"
LOAD_TREE = TREES / "scripts" / "load_tree.py"
MKDOCS = Path(__file__).parents[2] / "mkdocs.yml"

# This domain builds raw SQL with `sqlalchemy.text(...)`, which --opportunities
# mode reports.
_TEXT_DOMAIN = "tests/support/domains/opportunities/domain_text.py:domain"
_DOMAIN = "tests/support/domains/test19/domain19.py:domain"


def _tree(name: str, dest: Path) -> Path:
    """Copy the tree ``name`` into ``dest`` and mark the copy as the project root."""
    tree = dest / name
    shutil.copytree(TREES / name, tree)
    (tree / "pyproject.toml").touch()
    return tree


def _upgrade(*args):
    return runner.invoke(app, ["upgrade", *(str(arg) for arg in args)])


def _snapshot(tree: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(tree)): path.read_bytes()
        for path in sorted(tree.rglob("*"))
        if path.is_file()
    }


def _lines(result) -> list[str]:
    return result.stdout.splitlines()


def _load(tree: Path) -> dict:
    """Load the domain of ``tree`` in a fresh process and return its registry."""
    done = subprocess.run(
        [sys.executable, str(LOAD_TREE), str(tree), "shop.domain:shop"],
        capture_output=True,
        text=True,
        check=True,
        # The committed class-form tree is loaded in place, so no ``.pyc`` file
        # may land in it.
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    return json.loads(done.stdout)


class TestRoundTrip:
    def test_rewritten_tree_registers_the_same_elements(self, tmp_path):
        rewritten = _tree("round_trip", tmp_path)

        result = _upgrade(rewritten)

        assert result.exit_code == 0, result.stdout
        rewrote = [line for line in _lines(result) if line.startswith("rewrote ")]
        assert rewrote
        assert all(line.endswith(".py") for line in rewrote)
        sources = [p.read_text() for p in (rewritten / "shop").glob("*.py")]
        assert sources
        assert not any("@shop." in source for source in sources)
        committed = json.loads((TREES / "round_trip_registry.json").read_text())
        assert committed["elements"]
        assert _load(rewritten) == committed

    def test_rewritten_tree_matches_the_committed_class_form(self, tmp_path):
        rewritten = _tree("round_trip", tmp_path)

        _upgrade(rewritten)
        (rewritten / "pyproject.toml").unlink()

        expected = _snapshot(TREES / "round_trip_class_form")
        assert _snapshot(rewritten) == expected

    def test_committed_class_form_tree_loads_to_the_committed_registry(self):
        committed = json.loads((TREES / "round_trip_registry.json").read_text())
        loaded = _load(TREES / "round_trip_class_form")
        assert loaded == committed

    def test_rewritten_classes_state_no_domain(self, tmp_path):
        rewritten = _tree("round_trip", tmp_path)

        _upgrade(rewritten)

        sources = [p.read_text() for p in (rewritten / "shop").glob("*.py")]
        assert sources
        assert not any("domain=" in source for source in sources)
        assert not any("@shop." in source for source in sources)

    def test_register_without_options_in_the_folder_is_deleted(self, tmp_path):
        tree = _tree("round_trip", tmp_path)
        invoices = tree / "shop" / "invoices.py"

        check = _upgrade("--check", invoices, "--format", "json")
        _upgrade(invoices)

        by_code = {entry["code"]: entry for entry in json.loads(check.stdout)}
        found = by_code["OLD_REGISTER_IN_FOLDER"]
        assert found["element"].endswith("invoices.py:10")
        assert found["remediation"] == (
            "Delete this call. Invoice gets its domain from its folder."
        )
        text = invoices.read_text()
        assert "class Invoice(Aggregate):" in text
        assert "register(" not in text


class TestClassHeader:
    @pytest.fixture
    def project(self, tmp_path):
        return _tree("project", tmp_path)

    def test_rewrites_options_mixins_and_kept_lines(self, project):
        order = project / "src" / "shop" / "orders" / "order.py"

        result = _upgrade(order)

        assert result.exit_code == 0
        assert order.read_text() == (
            "# Orders and their mixins.\n"
            "from protean import Aggregate\n"
            "\n"
            "\n"
            "class AuditMixin:\n"
            "    audited = True\n"
            "\n"
            "\n"
            "class Order(AuditMixin, Aggregate):  # the order\n"
            "    pass\n"
            "\n"
            "\n"
            "class Base(Aggregate, abstract=True):\n"
            "    pass\n"
            "\n"
            "\n"
            "class Ledger(Aggregate, event_sourced=True):\n"
            "    pass\n"
            "\n"
            "\n"
            "class Journal(Aggregate, event_sourced=False):\n"
            "    pass\n"
        )

    def test_rewriting_one_file_changes_only_that_file(self, project):
        order = project / "src" / "shop" / "orders" / "order.py"
        before = _snapshot(project)

        _upgrade(order)

        after = _snapshot(project)
        changed = {name for name in before if before[name] != after[name]}
        assert changed == {str(order.relative_to(project))}

    def test_base_name_is_replaced_and_listed_once(self, project):
        bases = project / "src" / "shop" / "orders" / "bases.py"

        _upgrade(bases)

        assert bases.read_text() == (
            "from protean import Aggregate\n"
            "\n"
            "\n"
            "class AuditMixin:\n"
            "    audited = True\n"
            "\n"
            "\n"
            "class Basket(Aggregate, AuditMixin):\n"
            "    pass\n"
            "\n"
            "\n"
            "class Wishlist(Aggregate):\n"
            "    pass\n"
        )

    def test_decorator_finding_covers_the_header(self, tmp_path):
        tree = _tree("imports", tmp_path)

        result = _upgrade("--check", tree / "shop" / "bases.py", "--format", "json")

        entries = json.loads(result.stdout)
        assert [e["code"] for e in entries] == ["OLD_BASE_NAME", "OLD_DECORATOR"]
        assert entries[0]["detail"] == (
            "from protean.core.aggregate import BaseAggregate"
        )
        assert entries[1]["remediation"] == "class Order(Aggregate):"

    def test_orders_folder_states_no_domain(self, project):
        orders = project / "src" / "shop" / "orders"

        result = _upgrade(orders)

        assert result.exit_code == 0
        sources = [(orders / name).read_text() for name in ("order.py", "bases.py")]
        assert "class Order(AuditMixin, Aggregate):" in sources[0]
        assert "class Basket(Aggregate, AuditMixin):" in sources[1]
        assert not any("domain=" in source for source in sources)


class TestPlacement:
    def test_module_outside_the_folder_states_its_domain(self, tmp_path):
        project = _tree("project", tmp_path)
        reports = project / "app" / "reports.py"

        _upgrade(reports)

        text = reports.read_text()
        assert "class Report(Aggregate, domain=shop):" in text
        assert (
            'class Order(AuditMixin, Aggregate, domain=shop, stream_category="orders"):'
        ) in text
        assert "from shop.domain import shop" in text

    def test_unresolved_import_takes_the_fixture_rule(self, tmp_path):
        project = _tree("project", tmp_path)
        unresolved = project / "app" / "unresolved.py"

        _upgrade(unresolved)

        text = unresolved.read_text()
        assert "class Product(Aggregate):" in text
        assert text.endswith("    pass\n\n\ncatalog.register(Product)\n")

    def test_untraced_receiver_in_a_folder_takes_the_fixture_rule(self, tmp_path):
        project = _tree("project", tmp_path)
        fixtures = project / "src" / "shop" / "orders" / "fixtures.py"

        _upgrade(fixtures)

        text = fixtures.read_text()
        assert "class Sample(Aggregate):" in text
        assert text.endswith("    pass\n\n\ntest_domain.register(Sample)\n")

    def test_traverse_false_gives_each_class_its_domain(self, tmp_path):
        tree = _tree("traverse", tmp_path)

        result = _upgrade(tree)

        assert result.exit_code == 0
        assert (
            "class Order(Aggregate, domain=shop):"
            in (tree / "shop" / "orders.py").read_text()
        )

    def test_nearest_pyproject_sets_the_project_root(self, tmp_path):
        inner = _tree("traverse", tmp_path / "outer")
        (tmp_path / "outer" / "pyproject.toml").touch()
        # Without traverse=False, the folder rule applies, and it needs the root.
        (inner / "shop" / "domain.py").write_text(
            (TREES / "left" / "shop" / "domain.py").read_text()
        )

        _upgrade(inner)

        text = (inner / "shop" / "orders.py").read_text()
        assert "class Order(Aggregate):" in text
        assert "register(" not in text


class TestFixtureRule:
    def test_each_class_is_registered_after_it(self, tmp_path):
        tree = _tree("fixture_tests", tmp_path)
        module = tree / "test_orders.py"

        result = _upgrade(tree)

        assert result.exit_code == 0
        text = module.read_text()
        for header, register in [
            ("class Order(Aggregate):", "test_domain.register(Order)"),
            (
                "class LineItem(Entity, part_of=Order):",
                "test_domain.register(LineItem)",
            ),
            ("class Customer(Aggregate):", "test_domain.register(Customer)"),
            ("class Member(Customer, Aggregate):", "test_domain.register(Member)"),
        ]:
            assert text.index(header) < text.index(register)
        assert "domain=" not in text

    def test_register_line_follows_a_last_class_with_no_final_newline(self, tmp_path):
        tree = _tree("fixture_module", tmp_path)
        module = tree / "orders.py"
        module.write_text(module.read_text().rstrip("\n"))

        result = _upgrade(tree)

        assert result.exit_code == 0, result.stdout
        assert module.read_text().endswith(
            "class Order(Aggregate):\n    pass\n\n\ntest_domain.register(Order)\n"
        )

    def test_rewritten_test_passes(self, tmp_path):
        tree = _tree("fixture_tests", tmp_path)
        _upgrade(tree)
        assert "class Order(Aggregate):" in (tree / "test_orders.py").read_text()

        done = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-p",
                "no:cacheprovider",
                "-p",
                "no:randomly",
                ".",
            ],
            cwd=tree,
            capture_output=True,
            check=False,
            text=True,
        )

        assert done.returncode == 0, done.stdout
        assert "1 passed" in done.stdout


class TestRegisterCalls:
    @pytest.fixture
    def tree(self, tmp_path):
        return _tree("register", tmp_path)

    def test_options_move_to_the_class_and_the_call_is_deleted(self, tree):
        _upgrade(tree)

        assert (tree / "shop" / "orders.py").read_text() == (
            "from protean import Aggregate\n"
            "\n"
            "\n"
            'class Order(Aggregate, stream_category="orders"):\n'
            "    pass\n"
            "\n"
            "\n"
            'class Cart(Aggregate, stream_category="carts"):\n'
            "    pass\n"
        )

    def test_call_outside_the_folder_keeps_the_domain(self, tree):
        _upgrade(tree)

        text = (tree / "app" / "models.py").read_text()
        assert 'class Order(Aggregate, stream_category="orders"):' in text
        assert text.endswith("\nshop.register(Order)\n")

    def test_check_lists_the_register_call_with_its_fix(self, tree):
        declared = tree / "shop" / "declared.py"

        result = _upgrade("--check", declared, "--format", "json")

        entries = json.loads(result.stdout)
        assert len(entries) == 1
        assert entries[0]["code"] == "OLD_REGISTER_OPTIONS"
        assert entries[0]["element"].endswith("declared.py:9")
        assert entries[0]["remediation"] == (
            "Delete this call. Its options move to the class statement of Order."
        )


class TestImports:
    @pytest.fixture
    def tree(self, tmp_path):
        return _tree("imports", tmp_path)

    def test_one_protean_import_holds_domain_and_the_bases(self, tree):
        _upgrade(tree)

        text = (tree / "shop" / "orders.py").read_text()
        assert text.startswith("from protean import Aggregate, Domain, Event\n")
        assert "shop.domain" not in text
        assert "LOCAL = Domain" in text

    @pytest.mark.parametrize(
        "name, module",
        [("money.py", "protean.fields"), ("embedded.py", "protean.fields.embedded")],
    )
    def test_value_object_field_is_aliased(self, tree, name, module):
        path = tree / "shop" / name
        path.write_text(f"{path.read_text()}    kept = ValueObject(Missing)\n")

        _upgrade(tree)

        text = path.read_text()
        assert f"from {module} import ValueObject as EmbeddedValueObject\n" in text
        assert "kept = EmbeddedValueObject(Missing)" in text
        assert "class Money(ValueObject):" in text or (
            "class Address(ValueObject):" in text
        )
        assert " ValueObject(" not in text

    def test_base_name_outside_the_header_is_renamed(self, tree):
        messages = tree / "shop" / "messages.py"

        _upgrade(tree)

        text = messages.read_text()
        assert text.startswith("from protean import Command\n")
        assert "isinstance(message, Command)" in text
        assert "BaseCommand" not in text
        done = subprocess.run(
            [sys.executable, str(messages)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == 0, done.stderr

    def test_core_import_is_replaced(self, tree):
        _upgrade(tree)

        text = (tree / "shop" / "bases.py").read_text()
        assert text.startswith("from protean import Aggregate\n")
        assert "protean.core" not in text

    def test_attribute_reference_is_listed_and_left(self, tree):
        attribute = tree / "shop" / "attribute.py"
        before = attribute.read_bytes()

        check = _upgrade("--check", tree, "--format", "json")
        result = _upgrade(tree)

        codes = [
            e["code"]
            for e in json.loads(check.stdout)
            if e["element"].endswith("attribute.py:3")
        ]
        assert codes == ["OLD_BASE_NAME"]
        assert attribute.read_bytes() == before
        assert result.exit_code == 1
        assert "attribute.py:3: OLD_BASE_NAME Left unchanged" in result.stdout

    def test_two_line_header_keeps_its_break_in_json(self, tree):
        messages = tree / "shop" / "messages.py"

        as_json = _upgrade("--check", messages, "--format", "json")
        as_rich = _upgrade("--check", messages)

        headers = [e for e in json.loads(as_json.stdout) if e["element"].endswith(":8")]
        assert [e["code"] for e in headers] == ["OLD_BASE_NAME"]
        assert headers[0]["remediation"] == (
            "def dispatch(\n    message: Command,\n) -> None:"
        )
        assert "OLD_BASE_NAME def dispatch( message: Command, ) -> None:" in (
            as_rich.stdout
        )


class TestBaseImportInItsOwnGroup:
    """An old base import in its own import group is replaced in place (#3205)."""

    @pytest.fixture
    def app(self, tmp_path):
        return _tree("own_group", tmp_path) / "app"

    @pytest.mark.parametrize(
        "module, expected",
        [
            (
                "upcasters.py",
                (
                    "from typing import Any\n"
                    "\n"
                    "from protean import Upcaster\n"
                    "\n"
                    "\n"
                    "class Up(Upcaster):\n"
                    "    def upcast(self, data: Any) -> Any:\n"
                    "        return data\n"
                ),
            ),
            (
                "grouped.py",
                (
                    "# ruff: noqa: I001\n"
                    "from typing import Any\n"
                    "\n"
                    "from protean import Upcaster\n"
                    "\n"
                    "from app.values import DEFAULT\n"
                    "\n"
                    "\n"
                    "class Up(Upcaster):\n"
                    "    def upcast(self, data: Any) -> Any:\n"
                    "        return DEFAULT\n"
                ),
            ),
            (
                "models.py",
                (
                    "# ruff: noqa: F401, I001\n"
                    "from typing import Any\n"
                    "\n"
                    "from protean import Aggregate, Entity\n"
                    "\n"
                    "\n"
                    "class Order(Aggregate):\n"
                    "    pass\n"
                    "\n"
                    "\n"
                    "class Line(Entity):\n"
                    "    pass\n"
                ),
            ),
            (
                "orders.py",
                (
                    "# ruff: noqa: F401\n"
                    "from typing import Any\n"
                    "\n"
                    "from protean import Aggregate\n"
                    "\n"
                    "\n"
                    "class Order(Aggregate):\n"
                    "    pass\n"
                ),
            ),
        ],
        ids=[
            "only import group after it",
            "later import group",
            "two old imports in their own groups",
            "unused domain import",
        ],
    )
    def test_new_import_stands_where_the_old_one_stood(self, app, module, expected):
        result = _upgrade(app / module)

        assert result.exit_code == 0, result.output
        assert (app / module).read_text() == expected

    def test_check_lists_the_old_forms_of_every_file_in_the_folder(self, app):
        before = _snapshot(app)

        result = _upgrade("--check", app, "--format", "json")

        assert result.exit_code == 1, result.output
        assert _snapshot(app) == before
        elements = {e["element"] for e in json.loads(result.stdout)}
        for name in ("upcasters.py:3", "grouped.py:4", "models.py:4", "orders.py:7"):
            assert any(element.endswith(name) for element in elements), name


class TestImportSpacing:
    """The command never leaves three blank lines around an import it adds or deletes (#3212)."""

    ORDERS = (
        '"""Doc."""\n'
        "\n"
        "import datetime\n"
        "\n"
        "from protean import Aggregate, Domain\n"
        "\n"
        "\n"
        "class Order(Aggregate):\n"
        "    placed_at: datetime.datetime | None = None\n"
        "    name: str | None = None\n"
        "\n"
        "\n"
        "# ruff: noqa: F401, I001\n"
    )
    CUSTOMERS = (
        "from protean import Aggregate\n"
        "\n"
        "\n"
        "class Order(Aggregate):\n"
        "    name: str | None = None\n"
        "\n"
        "\n"
        "# ruff: noqa: I001\n"
    )
    BASE = "from protean.core.aggregate import BaseAggregate\n"
    NAMED = "class Order(BaseAggregate):\n    name = String()\n"
    NEW_NAMED = "class Order(Aggregate):\n    name: str | None = None\n"
    DATED = "class Order(BaseAggregate):\n    placed_at = DateTime()\n"
    NEW_DATED = (
        "class Order(Aggregate):\n    placed_at: datetime.datetime | None = None\n"
    )

    @pytest.fixture
    def app(self, tmp_path):
        return _tree("import_spacing", tmp_path) / "app"

    @staticmethod
    def _rewritten(path: Path, text: str) -> str:
        """Return what the command writes for a module that holds ``text``."""
        path.write_bytes(text.encode())
        result = _upgrade(path)
        assert result.exit_code == 0, result.output
        return path.read_bytes().decode()

    def test_added_standard_import_is_followed_by_one_blank_line(self, app):
        assert _upgrade(app).exit_code == 0

        assert (app / "orders.py").read_text() == self.ORDERS

    def test_no_blank_line_is_added_below_the_docstring(self, app):
        path = app / "orders.py"
        old = path.read_text().replace('"""Doc."""\n\n', '"""Doc."""\n')
        new = self.ORDERS.replace('"""Doc."""\n\n', '"""Doc."""\n')

        assert self._rewritten(path, old) == new

    def test_deleted_import_takes_the_blank_line_above_it(self, app):
        assert _upgrade(app).exit_code == 0

        assert (app / "customers.py").read_text() == self.CUSTOMERS

    def test_crlf_file_keeps_its_line_breaks(self, app):
        path = app / "orders.py"
        old = path.read_text().replace("\n", "\r\n")

        assert self._rewritten(path, old) == self.ORDERS.replace("\n", "\r\n")

    def test_second_run_changes_no_byte(self, app):
        assert _upgrade(app).exit_code == 0
        first = _snapshot(app)

        assert _upgrade(app).exit_code == 0

        assert _snapshot(app) == first

    @pytest.mark.parametrize(
        "old, new",
        [
            pytest.param(
                f"from protean.fields import String\n\n{BASE}\n\n{NAMED}",
                f"from protean import Aggregate\n\n\n{NEW_NAMED}",
                id="two deleted imports open the file",
            ),
            pytest.param(
                f"{BASE}\nimport attrs\n\nfrom protean import Domain\n\n\n"
                "class Order(BaseAggregate):\n    pass\n",
                "import attrs\n\nfrom protean import Aggregate, Domain\n\n\n"
                "class Order(Aggregate):\n    pass\n",
                id="the deleted first import merges into a later one",
            ),
            pytest.param(
                f"import attrs\n\n{BASE}\nimport zeta\n\n\n"
                "class Order(BaseAggregate):\n    pass\n",
                "from protean import Aggregate\nimport attrs\n\nimport zeta\n\n\n"
                "class Order(Aggregate):\n    pass\n",
                id="a deleted import between two groups",
            ),
            pytest.param(
                f"import attrs\n\n{BASE}from protean.fields import String\n\n\n{NAMED}",
                f"from protean import Aggregate\nimport attrs\n\n\n{NEW_NAMED}",
                id="adjacent deleted imports",
            ),
            pytest.param(
                '"""Doc."""\n\n'
                f"{BASE}\nfrom protean.fields import DateTime\n\nimport attrs\n\n\n"
                f"{DATED}",
                '"""Doc."""\n\nimport datetime\n\nfrom protean import Aggregate\n\n'
                f"import attrs\n\n\n{NEW_DATED}",
                id="a third-party group below the deleted imports",
            ),
            pytest.param(
                f"{BASE}from protean.fields import DateTime\n\n\n{DATED}",
                f"import datetime\n\nfrom protean import Aggregate\n\n\n{NEW_DATED}",
                id="a new import directly below the standard one",
            ),
            pytest.param(
                "import attrs\n\nfrom protean.fields import String\n"
                "# The base\nfrom protean import Aggregate\n\n\n"
                "class Order(Aggregate):\n    name = String()\n",
                "import attrs\n\n# The base\nfrom protean import Aggregate\n\n\n"
                f"{NEW_NAMED}",
                id="a comment below the deleted import",
            ),
            pytest.param(
                "\nfrom protean.fields import String\n\n"
                "from protean import Aggregate\n\n\n"
                "class Order(Aggregate):\n    name = String()\n",
                f"\nfrom protean import Aggregate\n\n\n{NEW_NAMED}",
                id="a file that opens with a blank line",
            ),
            pytest.param(
                "import attrs\n\nfrom protean.fields import String; import zeta\n\n\n"
                "from protean import Aggregate\n\n\n"
                "class Order(Aggregate):\n    name = String()\n",
                "import attrs\n\nimport zeta\n\n\n"
                f"from protean import Aggregate\n\n\n{NEW_NAMED}",
                id="a deleted import that shares its line",
            ),
            pytest.param(
                "import protean.fields.simple; from protean.fields import String\n"
                "from protean import Aggregate\n\n\n"
                "class Order(Aggregate):\n    name = String()\n",
                f"from protean import Aggregate\n\n\n{NEW_NAMED}",
                id="a deleted module import that shares a line with a deleted import",
            ),
            pytest.param(
                "from protean.fields import String; from protean.fields import Integer\n"
                "from protean import Aggregate\n\n\n"
                "class Order(Aggregate):\n    name = String()\n    size = Integer()\n",
                f"from protean import Aggregate\n\n\n{NEW_NAMED}"
                "    size: int | None = None\n",
                id="two deleted imports on one line",
            ),
            pytest.param(
                "import zeta; from protean.fields import String; "
                "from protean.fields import Integer\n"
                "from protean import Aggregate\n\n\n"
                "class Order(Aggregate):\n    name = String()\n    size = Integer()\n",
                f"import zeta\nfrom protean import Aggregate\n\n\n{NEW_NAMED}"
                "    size: int | None = None\n",
                id="two deleted imports after a statement on their line",
            ),
            pytest.param(
                f"import os\n{BASE}from protean.fields import DateTime\n\n\n{DATED}",
                "import datetime\nimport os\nfrom protean import Aggregate\n\n\n"
                f"{NEW_DATED}",
                id="a new standard import that joins a group",
            ),
            pytest.param(
                f"{BASE}from protean.fields import DateTime\n\n\n{DATED}".replace(
                    "\n", "\r\n"
                ),
                "import datetime\n\nfrom protean import Aggregate\n\n\n"
                f"{NEW_DATED}".replace("\n", "\r\n"),
                id="a new group in a CRLF file",
            ),
            pytest.param(
                "from protean.fields import String\n  \n"
                "from protean import Aggregate\n\n\n"
                "class Order(Aggregate):\n    name = String()\n",
                f"from protean import Aggregate\n\n\n{NEW_NAMED}",
                id="a line of spaces below the deleted first import",
            ),
            pytest.param(
                "from protean import Aggregate\n\n\n"
                "class Order(Aggregate):\n    name = String()\n\n\n"
                "x = 1 \\\n\nfrom protean.fields import String\n",
                f"from protean import Aggregate\n\n\n{NEW_NAMED}\n\nx = 1 \\\n\n",
                id="an empty line that ends a continued statement",
            ),
            pytest.param(
                "import attrs  # Windows root: C:\\\n\n"
                "from protean.fields import String\n\n\n"
                "from protean import Aggregate\n\n\n"
                "class Order(Aggregate):\n    name = String()\n",
                "import attrs  # Windows root: C:\\\n\n\n"
                f"from protean import Aggregate\n\n\n{NEW_NAMED}",
                id="a comment that ends with a backslash",
            ),
            pytest.param(
                "from protean import Aggregate\n\n\n"
                "class Order(Aggregate):\n    name = String()\n\n\n"
                "x = '#' \\\n\nfrom protean.fields import String\n",
                f"from protean import Aggregate\n\n\n{NEW_NAMED}\n\nx = '#' \\\n\n",
                id="a continued statement that holds a hash sign",
            ),
        ],
    )
    def test_blank_lines_around_the_imports(self, app, old, new):
        assert self._rewritten(app / "module.py", old) == new

    @pytest.mark.parametrize(
        "deleted",
        [
            "shop.register(Order)\nfrom protean.fields import String\n",
            "from protean.fields import String\nshop.register(Order)\n",
            (
                "shop.register(Order)\nshop.register(Item)\n\n\n"
                "from protean.fields import String\n"
            ),
        ],
        ids=["call then import", "import then call", "call then call"],
    )
    def test_deleted_statements_on_consecutive_lines_count_as_one(self, app, deleted):
        classes = (
            "class Order(Aggregate):\n    pass\n\n\n"
            "class Item(Aggregate):\n    pass\n\n\n"
        )
        last = "class Last(Aggregate):\n    name = String()\n"
        new_last = "class Last(Aggregate):\n    name: str | None = None\n"
        head = "from protean import Aggregate\n"
        old = f"{head}from app.domain import shop\n\n\n{classes}{deleted}\n\n{last}"

        rewritten = self._rewritten(app / "module.py", old)

        assert rewritten == f"{head}\n\n{classes}{new_last}"

    def test_written_class_below_a_deleted_import_has_two_blank_lines_above(
        self, tmp_path
    ):
        tree = _tree("value_object_from_entity/folder", tmp_path)
        path = tree / "shop" / "commands.py"

        rewritten = self._rewritten(
            path,
            "from shop.domain import shop\n"
            "from shop.items import Order, OrderItem\n"
            "from protean.fields import ValueObjectFromEntity\n\n"
            "from protean.core.command import BaseCommand\n"
            "class PlaceOrder(BaseCommand):\n"
            "    item = ValueObjectFromEntity(OrderItem)\n\n\n"
            "shop.register(PlaceOrder, part_of=Order)\n",
        )

        head, _, _ = rewritten.partition("    id: str")
        assert head == (
            "from protean import Command, ValueObject\n"
            "from shop.items import Order, OrderItem\n\n\n"
            "class OrderItemValueObject(ValueObject):\n"
        )

    def test_deletions_on_each_side_of_an_insertion_stay_apart(self):
        text = "import attrs\n\nimport old\nshop.register(Order)\n\nx = 1\n"
        source = SourceFile(Path("m.py"), text, ast.parse(text))
        offset = source.line_start(4)
        edits = [
            source.delete_lines(3, 3),
            source.delete_lines(4, 4),
            Edit(offset, offset, "import new\n"),
        ]

        assert source.rewrite(edits) == "import attrs\n\nimport new\n\nx = 1\n"

    def test_project_import_keeps_the_blank_line_above_the_deleted_one(self):
        text = "import attrs\n\nfrom protean.fields import String\n\n\nx = 1\n"
        source = SourceFile(Path("m.py"), text, ast.parse(text))
        changes = ImportChanges(project={"shop.models"})
        changes.discard("protean.fields", "String")
        changes.require("shop.models", "M")

        rewritten = source.rewrite(import_edits(source, changes))

        assert rewritten == ("import attrs\n\nfrom shop.models import M\n\n\nx = 1\n")


class TestKeepLinesBeforeInsertions:
    TEXT = "import os\n\nfrom protean.core.upcaster import BaseUpcaster\n"
    NEW = "from protean import Upcaster\n"

    def _source(self, text: str) -> SourceFile:
        return SourceFile(Path("m.py"), text, ast.parse(text))

    def test_deletion_over_blank_lines_starts_at_the_insertion(self):
        source = self._source(self.TEXT)
        start = source.line_start(3)
        deletion = Edit(source.line_start(2), len(self.TEXT), "")
        insertion = Edit(start, start, self.NEW)

        edits = source.keep_lines_before_insertions([deletion, insertion])

        assert edits == [Edit(start, len(self.TEXT), ""), insertion]
        assert source.apply(edits) == "import os\n\nfrom protean import Upcaster\n"

    def test_deletion_that_ends_at_the_insertion_keeps_the_blank_line_above(self):
        source = self._source(self.TEXT)
        end = len(self.TEXT)
        deletion = Edit(source.line_start(2), end, "")
        insertion = Edit(end, end, self.NEW)

        edits = source.keep_lines_before_insertions([deletion, insertion])

        assert edits == [Edit(source.line_start(3), end, ""), insertion]
        assert source.apply(edits) == "import os\n\nfrom protean import Upcaster\n"

    def test_deletion_is_cut_back_to_its_first_insertion(self):
        text = "import os\n\nimport sys\nimport json\n"
        source = self._source(text)
        first, second = source.line_start(3), source.line_start(4)
        deletion = Edit(source.line_start(2), len(text), "")
        insertions = [Edit(second, second, "a\n"), Edit(first, first, "b\n")]

        edits = source.keep_lines_before_insertions([deletion, *insertions])

        assert edits == [Edit(first, len(text), ""), *insertions]

    @pytest.mark.parametrize(
        "text, deletion, insertion",
        [
            (TEXT, (0, 58, ""), (11, NEW)),
            (TEXT, (10, 58, ""), (16, NEW)),
            (TEXT, (10, 58, ""), (11, "")),
            ("if True:\n\n    import os\n", (9, 24, ""), (14, "import sys\n")),
            (TEXT, (10, 11, ""), (11, NEW)),
            (TEXT, (10, 58, "pass\n"), (11, NEW)),
            (TEXT, (10, 58, ""), (58, "\n\nclass Up:\n    pass\n")),
        ],
        ids=[
            "code before the insertion",
            "insertion after code on its line",
            "empty insertion",
            "insertion after indentation",
            "insertion at the end of the deletion",
            "replacement",
            "insertion at the end that opens with a blank line",
        ],
    )
    def test_edits_are_unchanged(self, text, deletion, insertion):
        source = self._source(text)
        deleted = Edit(*deletion)
        offset, inserted = insertion
        added = Edit(offset, offset, inserted)

        edits = source.keep_lines_before_insertions([deleted, added])

        assert edits == [deleted, added]


class TestLeftUnchanged:
    @pytest.mark.parametrize(
        "module, reason",
        [
            ("twice.py", "Cart gets options from more than one statement"),
            ("unpacked.py", "unpacks its arguments with `*` or `**`"),
            ("positional.py", "passes an argument by position"),
            ("elsewhere.py", "Order is declared in another module"),
            ("foreign.py", "`other` is not the domain whose folder holds"),
            ("local.py", "Declare Draft at module level."),
        ],
    )
    def test_form_is_listed_and_left(self, tmp_path, module, reason):
        tree = _tree("left", tmp_path)
        path = tree / "shop" / module
        before = path.read_bytes()

        check = _upgrade("--check", path)
        result = _upgrade(path)

        assert reason in check.stdout
        assert check.exit_code == 1
        assert path.read_bytes() == before
        assert reason in result.stdout
        assert result.exit_code == 1

    def test_shared_folder_is_left(self, tmp_path):
        tree = _tree("shared", tmp_path)
        before = _snapshot(tree)

        result = _upgrade(tree)

        assert "more than one domain file shares this folder" in result.stdout
        assert result.exit_code == 1
        assert _snapshot(tree) == before

    @pytest.mark.parametrize("domain", ["shop", "unpacked", "starred"])
    def test_unsettled_root_path_is_left(self, tmp_path, domain):
        tree = _tree("rooted", tmp_path)
        before = _snapshot(tree)

        result = _upgrade(tree)

        assert f"the `root_path` of `{domain}` names a folder" in result.stdout
        assert result.exit_code == 1
        assert _snapshot(tree) == before

    @pytest.mark.parametrize(
        "config", ["domain.toml", "pyproject.toml", ".domain.toml"]
    )
    def test_nested_config_cuts_the_folder(self, tmp_path, config):
        tree = _tree("nested", tmp_path)
        billing = tree / "shop" / "billing"
        (billing / "domain.toml").rename(billing / config)
        (tree / "shop" / "legacy" / config).touch()

        result = _upgrade(tree)

        text = (billing / "invoice.py").read_text()
        assert "class Invoice(Aggregate):" in text
        assert "@shop.aggregate\nclass Receipt:" in text
        report = (tree / "shop" / "legacy" / "report.py").read_text()
        assert "class Report(Aggregate, domain=shop):" in report
        assert "`shop` is not the domain whose folder holds" in result.stdout
        assert result.exit_code == 1


class TestUnsafeRewrites:
    """Forms whose rewrite would fail when the module runs are listed and left."""

    @staticmethod
    def _module(tmp_path: Path, name: str) -> Path:
        (tmp_path / "pyproject.toml").touch()
        path = tmp_path / "test_orders.py"
        shutil.copy(TREES / "unsafe" / f"{name}.py", path)
        return path

    def test_abstract_class_gets_no_register_line(self, tmp_path):
        path = self._module(tmp_path, "abstract")

        result = _upgrade(path)

        assert result.exit_code == 0, result.stdout
        text = path.read_text()
        assert "class Base(Aggregate, abstract=True):" in text
        assert "register(" not in text

    def test_abstract_option_that_is_no_constant_is_left(self, tmp_path):
        path = self._module(tmp_path, "abstract_flag")
        before = path.read_bytes()

        result = _upgrade(path)

        assert result.exit_code == 1
        assert "cannot tell whether Base is abstract" in result.stdout
        assert path.read_bytes() == before

    @staticmethod
    def _run_test(path: Path, *args) -> None:
        """Run the one test function of the module at ``path`` on a new domain."""
        domain = Domain(name="Shop")
        with domain.domain_context():
            runpy.run_path(str(path))["test_orders"](domain, *args)

    def test_abstract_option_of_a_call_moves_and_the_call_goes(self, tmp_path):
        path = self._module(tmp_path, "abstract_call")

        result = _upgrade(path)

        assert result.exit_code == 0, result.stdout
        text = path.read_text()
        assert "class Base(Aggregate, abstract=True):" in text
        assert "register(" not in text
        self._run_test(path)

    def test_false_abstract_option_of_a_call_keeps_the_call(self, tmp_path):
        path = self._module(tmp_path, "abstract_false_call")

        result = _upgrade(path)

        assert result.exit_code == 0, result.stdout
        text = path.read_text()
        assert "class Order(Aggregate, abstract=False):" in text
        assert text.endswith("    test_domain.register(Order)\n")
        self._run_test(path)

    def test_abstract_option_of_a_call_that_is_no_constant_is_left(self, tmp_path):
        path = self._module(tmp_path, "abstract_flag_call")
        before = path.read_bytes()

        result = _upgrade(path)

        assert result.exit_code == 1
        assert "cannot tell whether Base is abstract" in result.stdout
        assert path.read_bytes() == before

    @pytest.mark.parametrize(
        ("name", "reason"),
        [
            ("abstract_beside_plain", "another call registers Base with no options"),
            ("abstract_in_raises", "a `pytest.raises` block holds a call"),
            (
                "abstract_in_raises_in_folder",
                "a `pytest.raises` block holds a call",
            ),
            ("abstract_number", "cannot tell whether Base is abstract"),
            ("abstract_none", "cannot tell whether Base is abstract"),
            ("abstract_unpacked_keywords", "cannot tell whether Base is abstract"),
        ],
    )
    def test_abstract_class_that_the_rewrite_would_break_is_left(
        self, tmp_path, name, reason
    ):
        path = self._module(tmp_path, name)
        before = path.read_bytes()

        result = _upgrade(path)

        assert result.exit_code == 1
        assert reason in " ".join(result.stdout.split())
        assert path.read_bytes() == before

    @pytest.mark.parametrize(
        "name",
        [
            "options_in_raises",
            "options_in_raises_in_folder",
            "options_in_raises_beside_decorator",
        ],
    )
    def test_call_with_options_that_a_test_expects_to_fail_is_left(
        self, tmp_path, name
    ):
        path = self._module(tmp_path, name)
        before = path.read_bytes()

        result = _upgrade(path)

        assert result.exit_code == 1
        output = " ".join(result.stdout.split())
        assert "a `pytest.raises` block holds a call that registers Order" in output
        assert path.read_bytes() == before

    def test_call_that_a_test_expects_to_fail_stays_beside_an_abstract_class(
        self, tmp_path
    ):
        path = self._module(tmp_path, "abstract_refused")

        result = _upgrade(path)

        assert result.exit_code == 0, result.stdout
        text = path.read_text()
        assert "class Base(Aggregate, abstract=True):" in text
        assert text.count("test_domain.register(") == 1
        self._run_test(path)

    def test_call_that_a_test_expects_to_fail_stays_in_a_domain_folder(self, tmp_path):
        path = self._module(tmp_path, "abstract_refused_in_folder")

        result = _upgrade(path)

        assert result.exit_code == 0, result.stdout
        text = path.read_text()
        assert "class Base(Aggregate, abstract=True):" in text
        assert text.endswith(
            "    with pytest.raises(IncorrectUsageError):\n        shop.register(Base)\n"
        )
        self._run_test(path)
        assert _upgrade(path).exit_code == 0
        assert path.read_text() == text

    @pytest.mark.parametrize(
        ("name", "line", "call"),
        [
            ("declared", "class Invoice(Aggregate):", "shop.register(Invoice)"),
            ("imported", "from shop.items import Order", "shop.register(Order)"),
            ("assigned", "class ItemVO(ValueObject):", "shop.register(ItemVO)"),
        ],
    )
    def test_module_level_call_in_a_raises_block_stays(
        self, tmp_path, name, line, call
    ):
        root = _tree("raises_in_folder", tmp_path)

        result = _upgrade(root)

        assert result.exit_code == 0, result.stdout
        text = (root / "shop" / f"{name}.py").read_text()
        assert line in text
        assert text.endswith(f"with pytest.raises(Exception):\n    {call}\n")

    def test_abstract_class_decorated_in_a_raises_block_is_rewritten(self, tmp_path):
        path = self._module(tmp_path, "abstract_decorator_in_raises")

        result = _upgrade(path)

        assert result.exit_code == 0, result.stdout
        assert "class Base(Aggregate, abstract=True, nonsense=3):" in path.read_text()
        self._run_test(path)

    def test_abstract_calls_that_fill_a_block_leave_pass(self, tmp_path):
        path = self._module(tmp_path, "abstract_calls_fill_block")

        result = _upgrade(path)

        assert result.exit_code == 0, result.stdout
        text = path.read_text()
        assert "class Order(Aggregate, abstract=True):" in text
        assert "class Payment(Aggregate, abstract=True):" in text
        assert "class Item(Entity, part_of=Order):" in text
        assert text.endswith("def test_orders(test_domain):\n    pass\n")
        self._run_test(path)
        assert _upgrade(path).exit_code == 0
        assert path.read_text() == text

    def test_kind_call_on_an_abstract_class_goes_with_the_reason(self, tmp_path):
        path = self._module(tmp_path, "abstract_kind_call")

        stdout = " ".join(_upgrade("--check", path).stdout.split())
        result = _upgrade(path)

        assert result.exit_code == 0, result.stdout
        assert "Base is abstract, and `register()` refuses an abstract class" in stdout
        assert "from its folder" not in stdout
        assert "test_domain.aggregate(" not in path.read_text()
        self._run_test(path)

    def test_registration_arguments_say_what_to_write(self, tmp_path):
        path = self._module(tmp_path, "registration_argument_forms")
        before = path.read_bytes()

        result = _upgrade("--check", path, "--format", "json")

        fixes = {
            int(entry["element"].rpartition(":")[2]): entry["remediation"]
            for entry in json.loads(result.stdout)
        }
        lines = before.decode().splitlines()
        by_line = {lines[number - 1].strip(): fix for number, fix in fixes.items()}
        decorated = by_line["@test_domain.aggregate(internal=True)"]
        assert "Make Order subclass `Aggregate`." in decorated
        assert "Drop `internal`, because `register()` takes no options." in decorated
        both = by_line[
            "test_domain.register(Payment, internal=True, auto_generated=True)"
        ]
        assert "no keyword for `internal` and `auto_generated`" in both
        assert "Drop `internal` and `auto_generated`, because" in both
        assert "subclass" not in both
        unset = by_line["test_domain.register(Refund, internal=False)"]
        assert "Drop `internal=False`, which changes nothing." in unset
        assert "takes no options" not in unset
        framework = by_line["test_domain.register(Invoice, framework=True)"]
        assert "no keyword for `framework`" in framework
        beside = by_line["@test_domain.aggregate"]
        assert "another statement that registers Cart is left unchanged" in beside
        assert _upgrade(path).exit_code == 1
        assert path.read_bytes() == before

    def test_registration_arguments_stay_in_the_call(self, tmp_path):
        path = self._module(tmp_path, "registration_arguments")

        result = _upgrade(path)

        assert result.exit_code == 1
        assert "a class statement has no keyword for `internal`" in result.stdout
        assert "a class statement has no keyword for `auto_generated`" in result.stdout
        text = path.read_text()
        assert "class Order(Aggregate):" in text
        assert "    test_domain.register(Order, internal=True)\n" in text
        assert "class OrderPlaced(Event):" in text
        assert (
            "    test_domain.register(OrderPlaced, part_of=Order, auto_generated=True)\n"
            in text
        )
        # An option with a class keyword moves as before.
        assert "class OrderShipped(Event, part_of=Order):" in text
        assert "    test_domain.register(OrderShipped)\n" in text

    def test_registration_argument_for_a_class_elsewhere_stays(self, tmp_path):
        path = self._module(tmp_path, "registration_arguments_elsewhere")
        before = path.read_bytes()

        result = _upgrade(path)

        assert result.exit_code == 1
        assert "a class statement has no keyword for `internal`" in result.stdout
        assert "Move these options to the class statement" not in result.stdout
        assert path.read_bytes() == before

    @pytest.mark.parametrize("name", ["bound_after", "rebound"])
    def test_option_the_class_statement_cannot_read_is_left(self, tmp_path, name):
        path = self._module(tmp_path, name)

        result = _upgrade(path)

        assert result.exit_code == 1
        assert "the options name `CATEGORY`" in result.stdout
        assert "register(Order, stream_category=CATEGORY)" in path.read_text()

    def test_option_of_a_call_in_another_function_is_left(self, tmp_path):
        path = self._module(tmp_path, "other_function")

        result = _upgrade(path)

        assert result.exit_code == 1
        assert "the options name `category`" in result.stdout

    def test_option_bound_before_the_class_moves(self, tmp_path):
        path = self._module(tmp_path, "bound_before")

        result = _upgrade(path)

        assert result.exit_code == 0, result.stdout
        text = path.read_text()
        assert "class Order(Aggregate, stream_category=CATEGORY):" in text
        assert "shop_domain.register(Order)" in text

    @pytest.mark.parametrize(
        ("name", "code"),
        [
            ("class_body_binds", "OLD_KIND_CALL"),
            ("class_body_rebinds", "OLD_KIND_CALL"),
            ("class_body_binds_in_block", "OLD_KIND_CALL"),
            ("class_body_binds_in_loop", "OLD_KIND_CALL"),
            ("class_body_binds_in_while", "OLD_KIND_CALL"),
            ("class_body_binds_in_outer_loop", "OLD_KIND_CALL"),
            ("class_body_binds_in_option", "OLD_KIND_CALL"),
            ("class_body_binds_in_other_option", "OLD_KIND_CALL"),
            ("class_body_binds_after_in_function", "OLD_KIND_CALL"),
            ("class_body_annotates_in_function", "OLD_KIND_CALL"),
            ("class_body_binds_for_register", "OLD_REGISTER_OPTIONS"),
        ],
    )
    def test_option_bound_by_the_class_body_around_the_call_is_left(
        self, tmp_path, name, code
    ):
        path = self._module(tmp_path, name)
        before = path.read_bytes()

        result = _upgrade(path)

        assert result.exit_code == 1
        line = next(
            number
            for number, text in enumerate(before.decode().splitlines(), 1)
            if "stream_category=" in text
        )
        entry = next(x for x in _lines(result) if f"{path.name}:{line}: " in x)
        assert (
            f"{code} Left unchanged: the options name `stream`, which the class "
            in (entry)
        )
        assert "statement of Order cannot read with this value." in entry
        assert (
            "The call and the class statement can read different values for `stream`."
            in entry
        )
        assert "Bind each name before" not in entry
        assert path.read_bytes() == before

    @pytest.mark.parametrize(
        "name",
        [
            "type_param_of_outer_class",
            "type_param_of_outer_class_in_lambda",
            "type_param_of_class_around_method",
            "type_param_of_function",
            "type_param_of_function_around_class_body",
            "type_param_of_class_statement",
            "type_param_tuple_of_function",
            "type_param_spec_of_function",
            "type_param_of_inner_function",
            "type_param_around_both_bound_in_class_body",
        ],
    )
    def test_option_that_reads_a_type_parameter_on_one_side_only_is_left(
        self, tmp_path, name
    ):
        path = self._module(tmp_path, name)
        before = path.read_bytes()

        result = _upgrade(path)

        assert result.exit_code == 1
        line = next(
            number
            for number, text in enumerate(before.decode().splitlines(), 1)
            if "stream_category=" in text
        )
        entry = next(x for x in _lines(result) if f"{path.name}:{line}: " in x)
        assert (
            "OLD_KIND_CALL Left unchanged: the options name `T`, which the class "
            "statement of Order cannot read with this value."
        ) in entry
        assert (
            "The call and the class statement can read different values for `T`. Move "
        ) in entry
        assert path.read_bytes() == before

    @pytest.mark.parametrize(
        "name",
        [
            "global_in_class_body",
            "global_in_function",
            "global_in_function_around_class_body",
            "global_bound_in_class_body",
            "global_bound_in_outer_class_body",
            "nonlocal_bound_in_class_body",
            "nonlocal_bound_in_outer_class_body",
            "global_bound_around_both",
            "global_bound_between",
            "nonlocal_bound_between",
            "global_bound_by_function_between",
        ],
    )
    def test_option_whose_value_a_declaration_changes_is_left(self, tmp_path, name):
        path = self._module(tmp_path, name)
        before = path.read_bytes()

        result = _upgrade(path)

        assert result.exit_code == 1
        assert (
            "OLD_KIND_CALL Left unchanged: the options name `stream`, which the class "
            "statement of Order cannot read with this value. The call and the class "
            "statement can read different values for `stream`."
        ) in result.stdout
        assert path.read_bytes() == before

    @pytest.mark.parametrize(
        "name", ["parameter_of_function", "parameter_hides_type_param"]
    )
    def test_option_that_reads_a_parameter_around_the_call_says_to_bind_the_name(
        self, tmp_path, name
    ):
        path = self._module(tmp_path, name)
        before = path.read_bytes()

        result = _upgrade(path)

        assert result.exit_code == 1
        assert (
            "the options name `T`, which the class statement of Order cannot read with "
            "this value. Bind each name before Order"
        ) in result.stdout
        assert path.read_bytes() == before

    @pytest.mark.parametrize("name", ["global_in_class_body", "global_in_function"])
    @pytest.mark.parametrize(
        ("old", "new"),
        [
            ('    stream = "function"\n', ""),
            ("global stream", "nonlocal stream"),
        ],
    )
    def test_option_moves_when_both_places_read_the_same_value(
        self, tmp_path, name, old, new
    ):
        path = self._module(tmp_path, name)
        text = path.read_text()
        assert text.count(old) == 1
        path.write_text(text.replace(old, new))

        result = _upgrade(path)

        assert result.exit_code == 0, result.stdout
        text = path.read_text()
        assert "class Order(Aggregate, stream_category=stream):" in text
        assert "domain.aggregate(" not in text

    def test_decorator_option_with_the_name_of_a_type_parameter_is_left(self, tmp_path):
        path = self._module(tmp_path, "type_param_of_decorated_class")
        before = path.read_bytes()

        result = _upgrade(path)

        assert result.exit_code == 1
        assert (
            "the options name `T`, which the class statement of Order cannot read with "
            "this value. The decorator and the class statement can read different values "
            "for `T`."
        ) in result.stdout
        assert "with the value it has at the decorator." in result.stdout
        assert path.read_bytes() == before

    def test_decorator_option_that_reads_no_type_parameter_moves(self, tmp_path):
        path = self._module(tmp_path, "type_param_of_decorated_class")
        text = path.read_text()
        assert text.count("str(T)") == 1
        path.write_text(text.replace("str(T)", "max(T for T in ['m'])"))

        result = _upgrade(path)

        assert result.exit_code == 0, result.stdout
        text = path.read_text()
        assert (
            "class Order[T](Aggregate, stream_category=max(T for T in ['m'])):" in text
        )
        assert "@domain.aggregate" not in text

    def test_option_whose_lambda_skips_the_global_of_the_class_body_moves(
        self, tmp_path
    ):
        path = self._module(tmp_path, "global_in_class_body")
        text = path.read_text()
        old, new = "category=stream)", 'category=max(["m"], key=lambda _: stream))'
        assert text.count(old) == 1
        path.write_text(text.replace(old, new))

        result = _upgrade(path)

        assert result.exit_code == 0, result.stdout
        assert "domain.aggregate(" not in path.read_text()

    @pytest.mark.parametrize(
        "name", ["type_param_around_both", "type_param_hidden_by_parameter"]
    )
    def test_option_that_reads_the_same_value_as_the_class_statement_moves(
        self, tmp_path, name
    ):
        path = self._module(tmp_path, name)

        result = _upgrade(path)

        assert result.exit_code == 0, result.stdout
        text = path.read_text()
        assert "class Order(Aggregate, stream_category=str(T)):" in text
        assert ".aggregate(" not in text

    def test_option_that_reads_a_name_every_class_body_has_is_left(self, tmp_path):
        path = self._module(tmp_path, "class_body_implicit_names")
        before = path.read_bytes()

        result = _upgrade(path)

        assert result.exit_code == 1
        for name, cls in (
            ("__qualname__", "Order"),
            ("__module__", "Payment"),
            ("__firstlineno__", "Refund"),
            ("__doc__", "Invoice"),
            ("stream", "Cart"),
        ):
            assert (
                f"the options name `{name}`, which the class statement of {cls} cannot"
            ) in result.stdout
        assert path.read_bytes() == before

    def test_option_that_reads_a_name_only_some_class_bodies_have_is_left(
        self, tmp_path
    ):
        path = self._module(tmp_path, "class_body_conditional_names")
        before = path.read_bytes()

        result = _upgrade(path)

        assert result.exit_code == 1
        for name, cls in (("__type_params__", "Order"), ("__annotations__", "Payment")):
            assert (
                f"the options name `{name}`, which the class statement of {cls} cannot"
            ) in result.stdout
        assert path.read_bytes() == before

    def test_option_that_reads_the_annotations_of_the_module_moves(self, tmp_path):
        path = self._module(tmp_path, "class_body_without_annotations")

        result = _upgrade(path)

        assert result.exit_code == 0, result.stdout
        text = path.read_text()
        assert (
            'class Order(Aggregate, stream_category=__annotations__["field"]):' in text
        )
        assert "domain.aggregate(" not in text

    def test_option_whose_lambda_or_comprehension_skips_the_class_body_moves(
        self, tmp_path
    ):
        path = self._module(tmp_path, "class_body_nested_scope_names")

        result = _upgrade(path)

        assert result.exit_code == 0, result.stdout
        text = path.read_text()
        for cls, option in (
            ("Order", 'max(["module"], key=lambda stream: stream)'),
            ("Payment", 'max(["m"], key=lambda _: stream)'),
            ("Refund", '"".join(stream for stream in "module")'),
            ("Invoice", '"".join(stream for _ in "m")'),
        ):
            assert f"class {cls}(Aggregate, stream_category={option}):" in text
        assert "domain.aggregate(" not in text

    def test_option_moves_when_a_lambda_binds_the_name_for_itself(self, tmp_path):
        path = self._module(tmp_path, "class_body_lambda_binds_in_other_option")

        result = _upgrade(path)

        assert result.exit_code == 0, result.stdout
        text = path.read_text()
        assert "stream_category=stream" in text
        assert "domain.aggregate(" not in text

    def test_option_whose_lambda_or_comprehension_reads_the_class_body_is_left(
        self, tmp_path
    ):
        path = self._module(tmp_path, "class_body_read_around_nested_scope")
        before = path.read_bytes()

        result = _upgrade(path)

        assert result.exit_code == 1
        for name, cls in (
            ("stream", "Order"),
            ("stream", "Payment"),
            ("Kind", "Refund"),
        ):
            assert (
                f"the options name `{name}`, which the class statement of {cls} cannot"
            ) in result.stdout
        assert path.read_bytes() == before

    def test_option_that_reads_the_module_docstring_moves(self, tmp_path):
        path = self._module(tmp_path, "class_body_without_docstring")

        result = _upgrade(path)

        assert result.exit_code == 0, result.stdout
        text = path.read_text()
        assert "class Order(Aggregate, stream_category=__doc__):" in text
        assert "domain.aggregate(" not in text

    def test_option_moves_when_the_class_body_binds_later_on_the_line(self, tmp_path):
        path = self._module(tmp_path, "class_body_binds_after")
        text = path.read_text()
        assert text.count(")\n    stream =") == 1
        path.write_text(text.replace(")\n    stream =", "); stream ="))

        result = _upgrade(path)

        assert result.exit_code == 0, result.stdout
        text = path.read_text()
        assert "class Order(Aggregate, stream_category=stream):" in text
        assert "domain.aggregate(" not in text

    @pytest.mark.parametrize(
        "name",
        [
            "class_body_reads_module",
            "class_body_binds_after",
            "class_body_outer_binds",
            "class_body_around_method",
            "class_body_in_loop",
            "class_body_separate_loop",
            "class_body_binds_after_in_block",
            "class_body_annotates",
            "class_body_assigns_call",
        ],
    )
    def test_option_that_reads_the_module_value_in_a_class_body_moves(
        self, tmp_path, name
    ):
        path = self._module(tmp_path, name)

        result = _upgrade(path)

        assert result.exit_code == 0, result.stdout
        text = path.read_text()
        assert "class Order(Aggregate, stream_category=stream):" in text
        assert "domain.aggregate(" not in text

    def test_option_bound_by_a_parameter_moves(self, tmp_path):
        path = self._module(tmp_path, "parameter")

        result = _upgrade(path)

        assert result.exit_code == 0, result.stdout
        text = path.read_text()
        assert "class Order(Aggregate, stream_category=category):" in text
        assert "test_domain.register(Order)\n" in text

    def test_kind_call_with_unpacked_classes_is_left(self, tmp_path):
        path = self._module(tmp_path, "unpacked_kind")
        before = path.read_bytes()

        check = _upgrade("--check", path)
        result = _upgrade(path)

        assert check.exit_code == 1
        assert "OLD_KIND_CALL" in check.stdout
        assert "unpacks its arguments" in check.stdout
        assert result.exit_code == 1
        assert path.read_bytes() == before

    def test_register_with_unpacked_classes_outside_a_folder_is_kept(self, tmp_path):
        path = self._module(tmp_path, "unpacked_register")

        result = _upgrade("--check", path)

        assert result.exit_code == 0, result.stdout

    def test_name_bound_in_a_nested_function_is_renamed_outside_it(self, tmp_path):
        path = self._module(tmp_path, "nested_binding")

        result = _upgrade(path)

        assert result.exit_code == 0, result.stdout
        text = path.read_text()
        assert "    return Aggregate, inner\n" in text
        assert "        return BaseAggregate\n" in text
        assert "protean.core.aggregate" not in text

    def test_base_name_a_function_binds_before_its_import_keeps_its_name(
        self, tmp_path
    ):
        path = self._module(tmp_path, "rebound_base_parameter")

        result = _upgrade(path)

        assert result.exit_code == 0, result.stdout
        module = runpy.run_path(str(path))
        assert module["make"](1) == (1, Aggregate)

    def test_base_name_a_class_body_binds_keeps_its_name(self, tmp_path):
        path = self._module(tmp_path, "rebound_base_class")

        result = _upgrade(path)

        assert result.exit_code == 0, result.stdout
        assert "from protean import Aggregate as BaseAggregate\n" in path.read_text()
        module = runpy.run_path(str(path))
        assert module["Holder"].kind.__name__ == "BaseAggregate"
        assert module["ROOT"] is Aggregate


class TestSkippedFiles:
    def test_skipped_folders_and_files_are_neither_listed_nor_changed(self, tmp_path):
        tree = tmp_path / "tree"
        old_form = (TREES / "skipped" / "old_form.py").read_text()
        for folder in ["site-packages", ".venv", ".hidden", "env", "__pycache__"]:
            (tree / folder).mkdir(parents=True)
            (tree / folder / "orders.py").write_text(old_form)
        (tree / "env" / "pyvenv.cfg").touch()
        (tmp_path / "outside").mkdir()
        (tmp_path / "outside" / "orders.py").write_text(old_form)
        (tree / "linked").symlink_to(tmp_path / "outside")
        (tree / "link.py").symlink_to(tmp_path / "outside" / "orders.py")
        (tree / "notes.txt").write_text(old_form)
        (tree / "orders.py").write_text(old_form)
        (tree / "pyproject.toml").touch()
        before = _snapshot(tree)

        check = _upgrade("--check", tree)
        result = _upgrade(tree)

        findings = [line for line in _lines(check) if "OLD_DECORATOR" in line]
        assert len(findings) == 1
        assert "tree/orders.py:4:" in findings[0]
        changed = {name for name in before if _snapshot(tree)[name] != before[name]}
        assert changed == {"orders.py"}
        assert result.exit_code == 0


class TestSyntaxError:
    @pytest.fixture
    def tree(self, tmp_path):
        tree = tmp_path / "tree"
        tree.mkdir()
        (tree / "pyproject.toml").touch()
        shutil.copy(TREES / "syntax" / "broken.py.txt", tree / "broken.py")
        shutil.copy(TREES / "skipped" / "old_form.py", tree / "orders.py")
        return tree

    def test_check_lists_the_error_and_the_old_form(self, tree, monkeypatch):
        monkeypatch.chdir(tree)
        broken = (tree / "broken.py").read_text()
        with pytest.raises(SyntaxError) as raised:
            ast.parse(broken)

        result = _upgrade("--check", ".")

        assert f"broken.py:1: SYNTAX_ERROR {raised.value.msg}" in _lines(result)
        assert "orders.py:4: OLD_DECORATOR class Order(Aggregate):" in _lines(result)
        assert result.exit_code == 1

    def test_rewrite_leaves_the_broken_file(self, tree):
        broken = (tree / "broken.py").read_bytes()

        result = _upgrade(tree)

        assert (tree / "broken.py").read_bytes() == broken
        assert "class Order(Aggregate):" in (tree / "orders.py").read_text()
        assert result.exit_code == 1

    def test_json_entry_carries_the_syntax_error_fields(self, tree, monkeypatch):
        monkeypatch.chdir(tree)
        (tree / "orders.py").unlink()

        result = _upgrade("--check", ".", "--format", "json")

        assert json.loads(result.stdout) == [
            {
                "code": "SYNTAX_ERROR",
                "level": "warning",
                "title": "File that Python cannot parse",
                "detail": "invalid syntax",
                "remediation": "Fix the syntax error, then run `protean upgrade` again.",
                "element": "broken.py:1",
                "sql": None,
            }
        ]
        assert result.exit_code == 1

    def test_rewrite_that_would_not_compile_leaves_the_forms(self, tree):
        (result,) = [r for r in scan(tree) if r.path.name == "orders.py"]
        assert result.forms[0].finding.remediation == "class Order(Aggregate):"
        result.rewritten = "def ("

        _check_compiles(result)

        assert result.rewritten is None
        assert not result.changed
        assert result.forms[0].finding.remediation == (
            "Left unchanged: the rewritten file would not compile "
            "(invalid syntax, line 1). Rewrite this form by hand."
        )


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads files of any mode")
class TestUnreadablePath:
    @pytest.fixture
    def tree(self, tmp_path):
        tree = tmp_path / "tree"
        (tree / "locked").mkdir(parents=True)
        (tree / "pyproject.toml").touch()
        shutil.copy(TREES / "skipped" / "old_form.py", tree / "locked" / "orders.py")
        shutil.copy(TREES / "skipped" / "old_form.py", tree / "secret.py")
        (tree / "locked").chmod(0)
        (tree / "secret.py").chmod(0)
        yield tree
        (tree / "locked").chmod(0o755)
        (tree / "secret.py").chmod(0o644)

    def test_check_lists_each_unreadable_path(self, tree, monkeypatch):
        monkeypatch.chdir(tree)

        result = _upgrade("--check", ".")

        assert _lines(result) == [
            "locked: UNREADABLE_PATH Permission denied",
            "secret.py:1: UNREADABLE_PATH Permission denied",
            "2 old form(s) found",
        ]
        assert result.exit_code == 1

    def test_json_entry_carries_the_unreadable_fields(self, tree, monkeypatch):
        monkeypatch.chdir(tree)

        result = _upgrade("--check", ".", "--format", "json")

        assert json.loads(result.stdout)[0] == {
            "code": "UNREADABLE_PATH",
            "level": "warning",
            "title": "File or folder that the command cannot read",
            "detail": "Permission denied",
            "remediation": "Make the path readable, then run `protean upgrade` again.",
            "element": "locked",
            "sql": None,
        }

    def test_rewrite_counts_each_unreadable_path_as_left(self, tree, monkeypatch):
        monkeypatch.chdir(tree)

        result = _upgrade(".")

        assert _lines(result)[-1] == "0 file(s) rewritten, 2 form(s) left unchanged"
        assert result.exit_code == 1

    def test_check_lists_a_locked_folder_that_a_file_imports_from(
        self, tree, monkeypatch
    ):
        shutil.copy(TREES / "skipped" / "old_form.py", tree / "orders.py")
        shop = tree / "shop"
        shop.mkdir()
        shop.chmod(0)
        monkeypatch.chdir(tree)

        try:
            result = _upgrade("--check", ".")
        finally:
            shop.chmod(0o755)

        assert "shop: UNREADABLE_PATH Permission denied" in _lines(result)
        assert result.exit_code == 1

    def test_check_lists_a_file_in_a_folder_it_can_only_list(self, tree, monkeypatch):
        (tree / "locked").chmod(0o444)
        monkeypatch.chdir(tree)

        result = _upgrade("--check", ".")

        assert "locked/orders.py:1: UNREADABLE_PATH Permission denied" in _lines(result)
        assert result.exit_code == 1

    def test_check_lists_the_files_of_a_target_it_can_only_list(
        self, tree, monkeypatch
    ):
        (tree / "locked").chmod(0o444)
        monkeypatch.chdir(tree)

        result = _upgrade("--check", "locked")

        assert "locked/orders.py:1: UNREADABLE_PATH Permission denied" in _lines(result)
        assert result.exit_code == 1


class TestEdges:
    @pytest.fixture
    def tree(self, tmp_path):
        return _tree("edges", tmp_path)

    @pytest.mark.parametrize(
        "module, header",
        [
            ("pkgdomain/models.py", "class Order(Aggregate):"),
            ("pkgdomain/relative.py", "class Cart(Aggregate):"),
            ("pkgdomain/dotted.py", "class Basket(Aggregate):"),
            ("aliased/orders.py", "class Order(Aggregate):"),
            ("notraverse/orders.py", "class Order(Aggregate, domain=domain):"),
            ("outside/user.py", "class Order(Aggregate, domain=shop):"),
            ("outside/kept_names.py", "class Order(Aggregate, domain=shop):"),
            ("outside/module_alias.py", "class Order(Aggregate, domain=pd.domain):"),
            ("outside/statements.py", "class Order(Aggregate, domain=domain):"),
            ("pkgdomain/sub/deep.py", "class Deep(Aggregate):"),
        ],
    )
    def test_receiver_traces_to_its_domain(self, tree, module, header):
        _upgrade(tree)

        text = (tree / module).read_text()
        assert header in text
        assert "register(" not in text

    def test_assigned_kind_call_keeps_its_targets(self, tree):
        path = tree / "pkgdomain" / "assigns.py"

        _upgrade(tree)

        text = path.read_text()
        assert text.endswith("P2: type = P\nS = T = Q\n")
        assert "class R(Aggregate):" in text

    def test_register_in_the_folder_on_an_imported_class(self, tree):
        path = tree / "pkgdomain" / "calls.py"

        result = _upgrade(tree)

        text = path.read_text()
        assert "domain.register(Order)\n" not in text
        assert "domain.register(Thing)\n" in text
        assert "domain.register(models.Order)\n" in text
        assert (
            "OLD_REGISTER_IN_FOLDER Left unchanged: Thing is declared in another "
            "module. Delete this call when the module of Thing is in this "
            "domain's folder. Otherwise keep it."
        ) in " ".join(result.stdout.split())
        assert (
            "OLD_KIND_CALL Left unchanged: models.Order is declared in another "
            "module. Move these options to the class statement of models.Order."
        ) in " ".join(result.stdout.split())

    def test_register_options_merge_into_the_decorated_class(self, tree):
        path = tree / "pkgdomain" / "merged.py"

        _upgrade(tree)

        assert path.read_text() == (
            "from protean import Aggregate\n\n\n"
            'class Order(Aggregate, stream_category="orders"):\n'
            "    pass\n"
        )

    def test_domain_import_listed_in_all_is_kept(self, tree):
        path = tree / "pkgdomain" / "exports.py"

        _upgrade(tree)

        text = path.read_text()
        assert text.startswith(
            "from protean import Aggregate\nfrom pkgdomain import domain\n"
        )
        assert "register(" not in text

    def test_domain_import_keeps_its_other_names(self, tmp_path):
        tree = _tree("kept_import", tmp_path)
        path = tree / "pkgdomain" / "orders.py"

        _upgrade(tree)

        text = path.read_text()
        assert "from pkgdomain import Domain\n" in text
        assert "class Order(Aggregate):" in text

    def test_deleted_register_call_keeps_each_block_valid(self, tree):
        path = tree / "pkgdomain" / "blocks.py"

        _upgrade(tree)

        text = path.read_text()
        assert text.endswith("if domain:\n    pass\nx = 1; pass  # fmt: skip\n")
        ast.parse(text)

    @pytest.mark.parametrize(
        "module, start",
        [
            (
                "stdlib_only.py",
                "import os\n\nfrom protean import Aggregate\n\n\nclass Order(",
            ),
            (
                "docstring_only.py",
                (
                    '"""Orders declared on a fixture domain."""\n\n'
                    "from protean import Aggregate\n\n\nclass Order("
                ),
            ),
            (
                "decorated_bare.py",
                "from protean import Aggregate\n\n\n@staticmethod\nclass Order(",
            ),
            (
                "constants_first.py",
                'from protean import Aggregate\n\nSTATUSES = ("new", "paid")\n',
            ),
        ],
    )
    def test_added_protean_import_is_set_apart_by_blank_lines(
        self, tree, module, start
    ):
        path = tree / "outside" / module

        _upgrade(tree)

        assert path.read_text().startswith(start)

    def test_added_base_joins_the_protean_import_in_name_order(self, tree):
        path = tree / "outside" / "merged_import.py"

        _upgrade(tree)

        assert "\nfrom protean import Aggregate, Domain, current_domain\n" in (
            path.read_text()
        )

    def test_long_class_statement_is_wrapped(self, tree):
        path = tree / "outside" / "typed.py"

        _upgrade(tree)

        assert path.read_text().endswith(
            "class Order[T](\n"
            "    Aggregate,\n"
            "    domain=domain,\n"
            '    stream_category="typed_orders",\n'
            '    suppress_checks=["AGGREGATE_TOO_LARGE"],\n'
            "):\n"
            "    pass\n"
        )

    def test_name_imported_from_a_module_that_binds_it_is_no_domain(self, tree):
        path = tree / "outside" / "registry_user.py"
        before = path.read_bytes()

        result = _upgrade("--check", path)

        assert _lines(result) == ["No old forms found."]
        assert path.read_bytes() == before

    def test_receivers_the_source_cannot_name(self, tree):
        path = tree / "outside" / "receivers.py"

        result = _upgrade(path)

        text = path.read_text()
        assert "@settings.handlers.event\nclass Ignored:\n" in text
        assert "    domain.aggregate(Order)\n" in text
        assert text.endswith(
            "class Report(Aggregate):\n    pass\n\n\nget_domain().register(Report)\n"
        )
        assert (
            "OLD_KIND_CALL Left unchanged: Order is declared in another module."
        ) in " ".join(result.stdout.split())
        assert "Ignored" not in result.stdout

    @pytest.mark.parametrize(
        "module, line",
        [("attr_match.py", "6"), ("attr_dotted.py", "7")],
    )
    def test_base_in_a_case_pattern_or_dotted_base_is_listed(self, tree, module, line):
        path = tree / "outside" / module

        result = _upgrade(path)

        left = [entry for entry in _lines(result) if "OLD_BASE_NAME" in entry]
        assert [entry.split(":")[1] for entry in left] == [line]
        assert "BaseAggregate" in path.read_text()

    def test_dotted_base_keeps_its_place_and_gets_no_second_kind(self, tree):
        path = tree / "outside" / "attr_dotted.py"

        _upgrade(tree)

        assert (
            "class Order(protean.core.aggregate.BaseAggregate, domain=domain):\n"
        ) in path.read_text()

    def test_parameter_that_shadows_a_base_name_is_kept(self, tree):
        path = tree / "outside" / "shadowed.py"

        _upgrade(tree)

        text = path.read_text()
        assert "def first(BaseAggregate):\n    return BaseAggregate\n" in text
        assert "class Legacy(Aggregate):\n" in text

    def test_file_that_does_not_decode_is_a_syntax_error(self, tree, monkeypatch):
        path = tree / "outside" / "not_utf8.py"
        shutil.copy(TREES / "encoding" / "not_utf8.py.txt", path)
        monkeypatch.chdir(tree)

        result = _upgrade("--check", path)

        assert _lines(result)[0] == (
            "outside/not_utf8.py:1: SYNTAX_ERROR "
            "the file is not utf-8 text: invalid continuation byte"
        )
        assert result.exit_code == 1

    def test_unrelated_register_and_decorator_are_not_old_forms(self, tree):
        path = tree / "outside" / "plain.py"
        before = path.read_bytes()

        result = _upgrade("--check", path)

        assert _lines(result) == ["No old forms found."]
        assert result.exit_code == 0
        assert path.read_bytes() == before

    def test_module_that_binds_a_kind_name_is_left(self, tree):
        path = tree / "outside" / "local_kind.py"
        before = path.read_bytes()

        result = _upgrade(path)

        text = " ".join(result.stdout.split())
        assert "this module binds `Aggregate` to a class other than Protean's" in text
        assert "this module binds `Entity` to a class other than Protean's" in text
        assert path.read_bytes() == before
        assert result.exit_code == 1

    def test_attribute_base_of_another_module_is_kept(self, tree):
        path = tree / "outside" / "attr_kind.py"

        _upgrade(tree)

        assert "class Order(models.Aggregate, Aggregate, domain=domain):" in (
            path.read_text()
        )

    def test_file_keeps_its_declared_encoding(self, tree):
        path = tree / "outside" / "latin.py"
        shutil.copy(TREES / "encoding" / "latin.py.txt", path)

        _upgrade(tree)

        data = path.read_bytes()
        assert data.startswith(b"# -*- coding: latin-1 -*-\n")
        assert b'GREETING = "caf\xe9"' in data
        assert b"class Order(Aggregate, domain=domain):" in data

    def test_guarded_base_import_is_rewritten_in_place(self, tree):
        path = tree / "outside" / "guarded.py"

        _upgrade(tree)

        text = path.read_text()
        assert "if TYPE_CHECKING:\n    from protean import ValueObject\n" in text
        assert "def describe(value: ValueObject) -> str:" in text

    def test_base_reached_through_an_attribute_is_left(self, tree):
        path = tree / "outside" / "attr_base.py"
        before = path.read_bytes()

        result = _upgrade(path)

        assert "`BaseAggregate` is reached through an attribute reference" in (
            " ".join(result.stdout.split())
        )
        assert path.read_bytes() == before

    def test_base_name_in_a_block_header_is_renamed(self, tree):
        path = tree / "outside" / "headers.py"

        _upgrade(tree)

        text = path.read_text()
        assert "    if issubclass(cls, Aggregate):\n" in text
        assert "    for base in (Aggregate,):\n" in text

    def test_fixture_kind_call_on_an_imported_class_is_left(self, tree):
        path = tree / "outside" / "fixture_kind.py"
        before = path.read_bytes()

        result = _upgrade(path)

        assert (
            "Left unchanged: Plain is declared in another module. Make Plain "
            "subclass `Aggregate` and register it in its domain."
        ) in " ".join(result.stdout.split())
        assert path.read_bytes() == before

    def test_unpacked_register_call_is_left(self, tree):
        path = tree / "outside" / "unpacked.py"
        before = path.read_bytes()

        result = _upgrade(path)

        left = [line for line in _lines(result) if "OLD_REGISTER_OPTIONS" in line]
        assert [line.split(":")[1] for line in left] == ["15", "16"]
        assert path.read_bytes() == before

    def test_kind_and_database_model_calls_become_register_calls(self, tree):
        path = tree / "outside" / "kind_call.py"

        _upgrade(tree)

        assert path.read_text() == (
            "from protean import Aggregate, DatabaseModel\n"
            "from pkgdomain import domain\n\n\n"
            "class Report(Aggregate):\n    pass\n\n\n"
            "class ReportModel(DatabaseModel, part_of=Report):\n    pass\n\n\n"
            "domain.register(Report)\n"
            "domain.register(ReportModel)\n"
        )

    def test_class_in_a_test_function_in_the_folder_is_left(self, tree):
        path = tree / "pkgdomain" / "test_local.py"

        result = _upgrade(path)

        assert "Declare Sample at module level." in " ".join(result.stdout.split())
        assert "@test_domain.aggregate" in path.read_text()

    def test_register_on_another_domain_in_the_folder_is_listed(self, tree):
        path = tree / "pkgdomain" / "foreign_register.py"
        before = path.read_text()

        result = _upgrade("--check", path)

        out = " ".join(result.stdout.split())
        assert result.exit_code == 1
        assert out.count("OLD_REGISTER_IN_FOLDER Left unchanged: `d` is not") == 2
        _upgrade(path)
        assert path.read_text() == before

    def test_register_follows_a_re_export_to_the_class(self, tree):
        path = tree / "pkgdomain" / "reexported.py"

        _upgrade(path)

        text = path.read_text()
        assert "domain.register(Order)\n" not in text
        assert "domain.register(Shared)\n" in text

    def test_aliased_public_base_gets_no_second_kind(self, tree):
        path = tree / "outside" / "public_alias.py"

        _upgrade(path)

        assert "class Order(Agg, domain=shop):\n" in path.read_text()

    def test_local_import_keeps_a_shadowing_parameter(self, tree):
        path = tree / "outside" / "local_shadow.py"

        _upgrade(path)

        assert path.read_text() == (
            "def build():\n"
            "    from protean import Aggregate\n\n"
            "    def echo(BaseAggregate):\n"
            "        return BaseAggregate\n\n"
            "    return Aggregate, echo\n"
        )

    def test_short_name_a_function_binds_keeps_the_old_name(self, tree):
        path = tree / "outside" / "captured.py"

        _upgrade(path)

        assert path.read_text() == (
            "from protean import Command as BaseCommand\n\n\n"
            "def resolve(Command):\n"
            "    return BaseCommand\n"
        )

    def test_titles_of_the_old_form_codes(self, tree, monkeypatch):
        monkeypatch.chdir(tree)

        result = _upgrade("--check", ".", "--format", "json")

        titles = {e["code"]: e["title"] for e in json.loads(result.stdout)}
        assert titles == {
            "OLD_DECORATOR": "Element declared with a removed decorator",
            "OLD_KIND_CALL": (
                "Element registered by calling a removed decorator method"
            ),
            "OLD_REGISTER_OPTIONS": "Element options passed to `register()`",
            "OLD_REGISTER_IN_FOLDER": (
                "Element registered with `register()` inside its domain's folder"
            ),
            "OLD_REGISTER_DATABASE_MODEL": (
                "Database model registered with the removed `register_database_model()`"
            ),
            "OLD_BASE_NAME": "Removed `Base*` name in use",
        }

    def test_project_without_pyproject_uses_the_target_as_root(self, tmp_path):
        tree = tmp_path / "tree"
        shutil.copytree(TREES / "edges", tree)

        _upgrade(tree)

        assert (
            "class Order(Aggregate):" in (tree / "pkgdomain" / "models.py").read_text()
        )


class TestOutput:
    def test_rewrite_prints_rewritten_files_left_forms_and_counts(
        self, tmp_path, monkeypatch
    ):
        tree = tmp_path / "tree"
        (tree / "shop").mkdir(parents=True)
        (tree / "pyproject.toml").touch()
        for name in ["__init__.py", "domain.py", "orders.py", "unpacked.py"]:
            shutil.copy(TREES / "left" / "shop" / name, tree / "shop" / name)
        shutil.copy(TREES / "skipped" / "old_form.py", tree / "shop" / "extra.py")
        monkeypatch.chdir(tree)

        result = _upgrade(".")

        lines = _lines(result)
        assert lines[:2] == ["rewrote shop/extra.py", "rewrote shop/orders.py"]
        assert lines[2].startswith("shop/unpacked.py:6: OLD_DECORATOR Left unchanged")
        assert lines[3:] == ["2 file(s) rewritten, 1 form(s) left unchanged"]
        assert result.exit_code == 1

    def test_check_prints_each_form_and_the_count(self, tmp_path, monkeypatch):
        tree = _tree("traverse", tmp_path)
        shutil.copy(TREES / "skipped" / "old_form.py", tree / "shop" / "more.py")
        monkeypatch.chdir(tree)
        before = _snapshot(tree)

        result = _upgrade("--check", ".")

        assert _lines(result) == [
            "shop/more.py:4: OLD_DECORATOR class Order(Aggregate, domain=shop):",
            "shop/orders.py:4: OLD_DECORATOR class Order(Aggregate, domain=shop):",
            "2 old form(s) found",
        ]
        assert result.exit_code == 1
        assert _snapshot(tree) == before

    def test_check_on_a_rewritten_tree_finds_nothing(self, tmp_path):
        tree = _tree("round_trip", tmp_path)
        _upgrade(tree)

        result = _upgrade("--check", tree)

        assert _lines(result) == ["No old forms found."]
        assert result.exit_code == 0

    def test_second_rewrite_changes_no_byte(self, tmp_path):
        tree = _tree("round_trip", tmp_path)
        first = _upgrade(tree)
        rewritten = _snapshot(tree)

        second = _upgrade(tree)

        assert first.exit_code == 0
        assert second.exit_code == 0
        assert _lines(second) == ["0 file(s) rewritten, 0 form(s) left unchanged"]
        assert _snapshot(tree) == rewritten

    def test_json_entry_carries_the_finding_fields(self, tmp_path, monkeypatch):
        tree = _tree("traverse", tmp_path)
        monkeypatch.chdir(tree)

        result = _upgrade("--check", ".", "--format", "json")

        assert json.loads(result.stdout) == [
            {
                "code": "OLD_DECORATOR",
                "level": "warning",
                "title": "Element declared with a removed decorator",
                "detail": "@shop.aggregate\nclass Order:",
                "remediation": "class Order(Aggregate, domain=shop):",
                "element": "shop/orders.py:4",
                "sql": None,
            }
        ]

    def test_paths_under_src_start_with_src(self, tmp_path, monkeypatch):
        project = _tree("project", tmp_path)
        monkeypatch.chdir(project)

        result = _upgrade("--check", "src")

        found = [line for line in _lines(result) if ": OLD_" in line]
        assert found
        assert all(line.startswith("src/") for line in found)
        assert (
            "src/shop/orders/order.py:9: OLD_DECORATOR "
            "class Order(AuditMixin, Aggregate):"
        ) in found

    def test_piped_line_is_not_wrapped(self, tmp_path):
        tree = _tree("left", tmp_path)

        done = subprocess.run(
            [sys.executable, "-m", "protean", "upgrade", "--check", "shop/twice.py"],
            cwd=tree,
            capture_output=True,
            check=False,
            text=True,
            env={**os.environ, "COLUMNS": "40"},
        )

        long_lines = [line for line in done.stdout.splitlines() if len(line) > 80]
        assert long_lines
        assert any(
            line.startswith("shop/twice.py:") and line.endswith("statement of Cart.")
            for line in long_lines
        )


class TestReadiness:
    def test_no_domain_runs_no_readiness_check(self, tmp_path):
        result = _upgrade("--check", tmp_path)

        assert _lines(result) == ["No old forms found."]
        assert result.exit_code == 0

    def test_readiness_block_follows_the_count_line(self, tmp_path):
        tree = _tree("traverse", tmp_path)

        result = _upgrade("--check", tree, "-d", _DOMAIN)

        lines = _lines(result)
        count = lines.index("1 old form(s) found")
        assert count == 1
        assert "health-check" in "\n".join(lines[count + 1 :])
        assert result.exit_code == 1

    def test_parity_with_the_removed_command(self, tmp_path):
        result = _upgrade(
            "--check",
            tmp_path,
            "-d",
            _TEXT_DOMAIN,
            "--opportunities",
            "--format",
            "json",
        )

        expected = json.loads((TREES / "parity_main.json").read_text())
        assert json.loads(result.stdout) == expected

    def test_failing_domain_with_no_old_form_exits_2(self, tmp_path):
        result = _upgrade("--check", tmp_path, "-d", "missing/domain.py:domain")

        assert result.exit_code == 2
        assert result.stdout == ""
        assert "Could not import 'domain'" in result.stderr

    def test_failing_domain_with_an_unparsed_file_exits_1_with_a_note(self, tmp_path):
        shutil.copy(TREES / "syntax" / "broken.py.txt", tmp_path / "broken.py")

        result = _upgrade("--check", tmp_path, "-d", "missing/domain.py:domain")

        assert result.exit_code == 1
        assert "SYNTAX_ERROR" in result.stdout
        assert "can load once Python can read and parse each file" in " ".join(
            result.stderr.split()
        )

    @pytest.mark.parametrize("fmt", ["rich", "json"])
    def test_failing_domain_with_old_forms_exits_1_with_a_note(self, tmp_path, fmt):
        tree = _tree("traverse", tmp_path)

        result = _upgrade(
            "--check", tree, "-d", "missing/domain.py:domain", "--format", fmt
        )

        assert result.exit_code == 1
        assert "The domain loads once `protean upgrade" in result.stderr
        if fmt == "json":
            entries = json.loads(result.stdout)
            assert [e["code"] for e in entries] == ["OLD_DECORATOR"]
        else:
            assert "1 old form(s) found" in result.stdout

    @pytest.mark.parametrize("name", ["by_hand", "rewritable"])
    def test_the_note_names_the_forms_left_to_the_author(self, tmp_path, name):
        tree = _tree(f"readiness/{name}", tmp_path)

        result = _upgrade("--check", tree, "-d", "missing/domain.py:domain")

        assert result.exit_code == 1
        by_hand = "you change each form that the fix leaves to you."
        rewrite = f"`protean upgrade {tree}` rewrites the old forms and "
        assert result.stderr.splitlines()[-1] == (
            f"The domain can load once {rewrite if name == 'rewritable' else ''}{by_hand}"
        )


class TestModes:
    @pytest.mark.parametrize(
        "args",
        [
            ["-d", _DOMAIN],
            ["--format", "json"],
            ["--opportunities"],
            ["--pinned-version", "0.18"],
        ],
    )
    def test_check_only_options_exit_2_without_writing(self, tmp_path, args):
        tree = _tree("traverse", tmp_path)
        before = _snapshot(tree)

        result = _upgrade(tree, *args)

        assert result.exit_code == 2
        assert "applies only with --check" in " ".join(result.stderr.split())
        assert _snapshot(tree) == before

    @pytest.mark.parametrize(
        "args", [["--opportunities"], ["--pinned-version", "0.18"]]
    )
    def test_domain_only_options_exit_2(self, tmp_path, args):
        result = _upgrade("--check", tmp_path, *args)

        assert result.exit_code == 2
        assert "applies only with --domain" in " ".join(result.stderr.split())

    @pytest.mark.parametrize("args", [["--check"], []])
    def test_missing_path_exits_2(self, tmp_path, args):
        result = _upgrade(*args, tmp_path / "missing")

        assert result.exit_code == 2
        assert "Path not found" in " ".join(result.stderr.split())
        assert not (tmp_path / "missing").exists()

    def test_no_path_exits_2(self):
        result = _upgrade("--check")

        assert result.exit_code == 2
        assert "Missing argument" in result.stderr

    def test_path_that_is_no_python_file_exits_2(self, tmp_path):
        notes = tmp_path / "notes.txt"
        notes.write_text("@shop.aggregate\n")

        result = _upgrade(notes)

        assert result.exit_code == 2
        assert "Not a Python file or a folder" in " ".join(result.stderr.split())
        assert notes.read_text() == "@shop.aggregate\n"

    def test_upgrade_check_is_no_longer_a_command(self):
        result = runner.invoke(app, ["upgrade-check", "--help"])

        assert result.exit_code == 2
        assert "No such command" in result.stderr

    def test_mkdocs_lists_no_upgrade_check_page(self):
        assert "upgrade-check" not in MKDOCS.read_text()


class TestBindings:
    @pytest.mark.parametrize(
        "source",
        [
            "import BaseAggregate",
            "BaseAggregate = 1",
            "del BaseAggregate",
            "def BaseAggregate(): pass",
            "class BaseAggregate: pass",
            "try:\n    pass\nexcept Exception as BaseAggregate:\n    pass",
            "match x:\n    case [*BaseAggregate]:\n        pass",
            "match x:\n    case {**BaseAggregate}:\n        pass",
            "def f(BaseAggregate): pass",
        ],
    )
    def test_each_binding_form_binds_the_name(self, source):
        assert any(
            _binds(node, "BaseAggregate") for node in ast.walk(ast.parse(source))
        )

    def test_load_binds_no_name(self):
        tree = ast.parse("print(BaseAggregate)")

        assert not any(_binds(node, "BaseAggregate") for node in ast.walk(tree))


class TestDomainFiles:
    """A domain file is a module that binds a name to a call of Protean's ``Domain``."""

    @pytest.mark.parametrize(
        "source",
        [
            "from protean import Domain\nshop = Domain()\n",
            "from protean.domain import Domain as D\nshop = D()\n",
            "import protean\nshop = protean.Domain()\n",
            "import protean.domain\nshop = protean.domain.Domain()\n",
            "import protean as p\nshop = p.Domain()\n",
            "from protean import domain\nshop = domain.Domain()\n",
        ],
    )
    def test_call_of_protean_domain_is_a_domain(self, source):
        assert list(module_domains(ast.parse(source))) == ["shop"]

    @pytest.mark.parametrize(
        "source",
        [
            "class Domain:\n    pass\n\nshop = Domain()\n",
            "from billing import Domain\nshop = Domain()\n",
            "import billing\nshop = billing.Domain()\n",
            "import protean\nshop = protean.make().Domain()\n",
        ],
    )
    def test_call_of_another_domain_class_is_no_domain(self, source):
        assert module_domains(ast.parse(source)) == {}
