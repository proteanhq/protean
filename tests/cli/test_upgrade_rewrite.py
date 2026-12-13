"""``protean upgrade`` rewrites the decorator form as the class form.

Each test copies a tree from ``tests/support/upgrade_trees`` into ``tmp_path``
and runs the command on the copy.
"""

import ast
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from protean.cli import app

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
        original = _tree("round_trip", tmp_path / "original")
        rewritten = _tree("round_trip", tmp_path / "rewritten")

        result = _upgrade(rewritten)

        assert result.exit_code == 0, result.stdout
        before, after = _load(original), _load(rewritten)
        assert before["elements"]
        assert after == before
        committed = json.loads((TREES / "round_trip_registry.json").read_text())
        assert after == committed

    def test_rewritten_tree_matches_the_committed_class_form(self, tmp_path):
        rewritten = _tree("round_trip", tmp_path)

        _upgrade(rewritten)
        (rewritten / "pyproject.toml").unlink()

        expected = _snapshot(TREES / "round_trip_class_form")
        assert _snapshot(rewritten) == expected

    def test_committed_class_form_tree_loads_to_the_committed_registry(self):
        committed = json.loads((TREES / "round_trip_registry.json").read_text())
        assert _load(TREES / "round_trip_class_form") == committed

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
        assert text.endswith("\n\ncatalog.register(Product)\n")

    def test_untraced_receiver_in_a_folder_takes_the_fixture_rule(self, tmp_path):
        project = _tree("project", tmp_path)
        fixtures = project / "src" / "shop" / "orders" / "fixtures.py"

        _upgrade(fixtures)

        text = fixtures.read_text()
        assert "class Sample(Aggregate):" in text
        assert text.endswith("\n\ntest_domain.register(Sample)\n")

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
        _upgrade(tree)

        text = (tree / "shop" / name).read_text()
        assert f"from {module} import ValueObject as ValueObjectField\n" in text
        assert "= ValueObjectField(" in text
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

        assert "two domain files share one folder" in result.stdout
        assert result.exit_code == 1
        assert _snapshot(tree) == before

    def test_unsettled_root_path_is_left(self, tmp_path):
        tree = _tree("rooted", tmp_path)
        before = _snapshot(tree)

        result = _upgrade(tree)

        assert "the `root_path` of `shop` names a folder" in result.stdout
        assert result.exit_code == 1
        assert _snapshot(tree) == before

    @pytest.mark.parametrize(
        "config", ["domain.toml", "pyproject.toml", ".domain.toml"]
    )
    def test_nested_config_cuts_the_folder(self, tmp_path, config):
        tree = _tree("nested", tmp_path)
        billing = tree / "shop" / "billing"
        (billing / "domain.toml").rename(billing / config)

        result = _upgrade(tree)

        text = (billing / "invoice.py").read_text()
        assert "class Invoice(Aggregate):" in text
        assert "@shop.aggregate\nclass Receipt:" in text
        assert "`shop` is not the domain whose folder holds" in result.stdout
        assert result.exit_code == 1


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

    def test_upgrade_check_is_no_longer_a_command(self):
        result = runner.invoke(app, ["upgrade-check", "--help"])

        assert result.exit_code == 2
        assert "No such command" in result.stderr

    def test_mkdocs_lists_no_upgrade_check_page(self):
        assert "upgrade-check" not in MKDOCS.read_text()
