"""The mypy plugin in a project folder of its own, with a config file, a cache or a daemon.

Each test copies fixtures into ``tmp_path``, because the plugin reads the domain's
config file and looks for child entities from the folder of mypy's config file.
"""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from mypy import api as mypy_api
from mypy.options import Options

from protean.ext._mypy_identity import DomainIdentity, read_domain_identity
from protean.ext._mypy_parents import ParentModules
from protean.utils import IdentityType
from tests.ext.test_class_form_no_plugin import _pyright_results

_FIXTURES = Path(__file__).parent / "fixtures" / "plugin_checks"
_SHOP = _FIXTURES / "shop"
_MYPY_CONFIG = "[mypy]\nplugins = protean.ext.mypy_plugin\nstrict = true\n"


class Project:
    """A folder with a mypy config file and copies of fixture modules."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.write("mypy.ini", _MYPY_CONFIG)

    def write(self, name: str, text: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def set_identity(self, identity_type: str, name: str = "domain.toml") -> None:
        self.write(name, f'identity_type = "{identity_type}"\n')

    def copy(self, source: Path, name: str | None = None) -> None:
        shutil.copyfile(source, self.root / (name or source.name))

    def edit_file(self, name: str, old: str, new: str) -> None:
        text = (self.root / name).read_text()
        assert old in text
        (self.root / name).write_text(text.replace(old, new))

    def check(self, *files: str, cache: bool = False) -> list[str]:
        """Return each line that mypy prints about *files*, with no file path."""
        cache_dir = str(self.root / ".cache") if cache else "/dev/null"
        stdout, stderr, status = mypy_api.run(
            [
                "--config-file",
                str(self.root / "mypy.ini"),
                "--cache-dir",
                cache_dir,
                "--no-error-summary",
                *(str(self.root / file) for file in files),
            ]
        )
        assert status in (0, 1), stdout + stderr
        assert stderr == ""
        return _readable(stdout, self.root)


def _readable(stdout: str, root: Path) -> list[str]:
    """Return the lines of *stdout*, sorted, with file names relative to *root*."""
    lines = stdout.replace(f"{root}/", "").splitlines()
    return sorted(
        re.sub(r'(Revealed type is ".*?) "$', r'\1"', line)
        for line in lines
        if not line.startswith(("Daemon ", "Found ", "Success"))
    )


def _revealed(lines: list[str]) -> list[str]:
    return [match[1] for line in lines if (match := re.search(r'type is "(.+)"', line))]


def _errors(lines: list[str]) -> list[str]:
    return [line.split(": error: ")[1] for line in lines if ": error: " in line]


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Project:
    # The plugin also reads a config file two folders up, so the project sits
    # below folders that hold none.
    root = tmp_path / "above" / "between" / "project"
    root.mkdir(parents=True)
    monkeypatch.chdir(root)
    return Project(root)


@pytest.fixture
def identity_project(project: Project) -> Project:
    project.copy(_FIXTURES / "identity.py")
    return project


class TestIdentityType:
    """The config files decide the type of the added ``id`` and of a child's link."""

    @pytest.mark.parametrize(
        ("identity_type", "revealed", "error"),
        [
            ("string", "str", None),
            (
                "integer",
                "int",
                (
                    'Argument "id" to "Order" has incompatible type "str"; '
                    'expected "int"  [arg-type]'
                ),
            ),
            (
                "uuid",
                "uuid.UUID",
                (
                    'Argument "id" to "Order" has incompatible type "str"; '
                    'expected "UUID"  [arg-type]'
                ),
            ),
        ],
    )
    def test_id_takes_the_identity_type(
        self,
        identity_project: Project,
        identity_type: str,
        revealed: str,
        error: str | None,
    ) -> None:
        identity_project.set_identity(identity_type)
        lines = identity_project.check("identity.py")
        assert _revealed(lines) == [revealed, revealed]
        assert _errors(lines) == ([error] if error else [])

    def test_no_config_file_gives_str(self, identity_project: Project) -> None:
        assert _revealed(identity_project.check("identity.py")) == ["str", "str"]

    def test_pyproject_section(self, identity_project: Project) -> None:
        identity_project.write(
            "pyproject.toml", '[tool.protean]\nidentity_type = "integer"\n'
        )
        assert _revealed(identity_project.check("identity.py")) == ["int", "int"]

    def test_hidden_domain_file_beside_a_plain_pyproject(
        self, identity_project: Project
    ) -> None:
        identity_project.set_identity("uuid", ".domain.toml")
        identity_project.write("pyproject.toml", '[project]\nname = "shop"\n')
        lines = identity_project.check("identity.py")
        assert _revealed(lines) == ["uuid.UUID", "uuid.UUID"]

    def test_two_folders_with_different_types_give_any(
        self, identity_project: Project
    ) -> None:
        identity_project.set_identity("integer", "sales/domain.toml")
        identity_project.set_identity("uuid", "stock/domain.toml")
        lines = identity_project.check("identity.py")
        assert _revealed(lines) == ["Any", "Any"]
        assert _errors(lines) == []

    @pytest.mark.parametrize(
        "text",
        [
            'identity_type = "${UNSET_VAR}"\n',
            '[databases.default]\ndatabase_uri = "${UNSET_VAR}"\n',
        ],
    )
    def test_refused_file_gives_one_error(
        self,
        identity_project: Project,
        text: str,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.delenv("UNSET_VAR", raising=False)
        identity_project.write("domain.toml", text)
        lines = identity_project.check("identity.py")
        assert _revealed(lines) == ["Any", "Any"]
        [error] = _errors(lines)
        assert error.startswith(
            "Cannot read the domain's identity_type from domain.toml: "
        )
        assert "UNSET_VAR" in error
        assert error.endswith("  [misc]")

    def test_malformed_file_gives_one_error(self, identity_project: Project) -> None:
        identity_project.write("domain.toml", "identity_type =\n")
        lines = identity_project.check("identity.py")
        assert _revealed(lines) == ["Any", "Any"]
        [error] = _errors(lines)
        assert error.startswith(
            "Cannot read the domain's identity_type from domain.toml: "
        )
        assert error.endswith("  [misc]")

    def test_refused_file_is_reported_again_with_a_cache(
        self, identity_project: Project
    ) -> None:
        identity_project.write("domain.toml", "identity_type =\n")
        first = identity_project.check("identity.py", cache=True)
        assert len(_errors(first)) == 1
        assert identity_project.check("identity.py", cache=True) == first

    def test_refused_file_in_a_subfolder_gives_any_and_no_error(
        self, identity_project: Project, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("UNSET_VAR", raising=False)
        identity_project.write(
            "sales/domain.toml",
            '[databases.default]\ndatabase_uri = "${UNSET_VAR}"\n',
        )
        lines = identity_project.check("identity.py")
        assert _revealed(lines) == ["Any", "Any"]
        assert _errors(lines) == []


class TestReadDomainIdentity:
    """Which config files count, read with no mypy run."""

    def test_no_file(self, project: Project) -> None:
        identity = read_domain_identity(project.root)
        assert identity == DomainIdentity()
        assert identity.identity_type is IdentityType.STRING

    def test_own_file_wins_over_the_folder_above(self, project: Project) -> None:
        project.set_identity("integer")
        project.set_identity("uuid", "../domain.toml")
        identity = read_domain_identity(project.root)
        assert identity.sources == {"domain.toml": "integer"}
        assert identity.identity_type is IdentityType.INTEGER

    def test_file_two_folders_above_is_read(self, project: Project) -> None:
        project.set_identity("uuid", "../../domain.toml")
        identity = read_domain_identity(project.root)
        assert identity.sources == {"../../domain.toml": "uuid"}

    def test_hidden_file_is_read_before_the_others(self, project: Project) -> None:
        for folder in (".", "sales"):
            project.set_identity("integer", f"{folder}/.domain.toml")
            project.set_identity("uuid", f"{folder}/domain.toml")
        identity = read_domain_identity(project.root)
        assert identity.sources == {
            ".domain.toml": "integer",
            "sales/.domain.toml": "integer",
        }

    def test_hidden_folders_and_virtual_environments_are_skipped(
        self, project: Project
    ) -> None:
        project.set_identity("integer", ".venv/domain.toml")
        project.set_identity("integer", "env/lib/domain.toml")
        project.write("env/pyvenv.cfg", "")
        assert read_domain_identity(project.root).sources == {}

    def test_file_that_sets_no_type_counts_as_string(self, project: Project) -> None:
        project.write("sales/domain.toml", "debug = true\n")
        project.set_identity("integer", "stock/domain.toml")
        identity = read_domain_identity(project.root)
        assert identity.sources == {
            "sales/domain.toml": "string",
            "stock/domain.toml": "integer",
        }
        assert identity.identity_type is None

    @pytest.mark.parametrize(
        "text",
        [
            '[project]\nname = "shop"\n',
            '[project]\ndependencies = ["protean"]\n',
            '[project]\ndependencies = ["protean"]\n[tool.ruff]\n',
            "[project\n# protean\n",
        ],
    )
    def test_pyproject_with_no_protean_section_is_no_config_file(
        self, project: Project, text: str
    ) -> None:
        project.write("pyproject.toml", text)
        assert read_domain_identity(project.root) == DomainIdentity()

    def test_pyproject_that_is_not_text_is_no_config_file(
        self, project: Project
    ) -> None:
        (project.root / "sales").mkdir()
        (project.root / "sales" / "pyproject.toml").write_bytes(b"\xff\xfe protean")
        assert read_domain_identity(project.root) == DomainIdentity()

    @pytest.mark.parametrize("text", ["tool = 1 # protean\n", "[tool]\nprotean = 1\n"])
    def test_pyproject_section_that_is_no_table_is_refused(
        self, project: Project, text: str
    ) -> None:
        project.write("pyproject.toml", text)
        identity = read_domain_identity(project.root)
        assert identity.identity_type is None
        assert identity.error is not None
        assert "must be a table" in identity.error

    def test_malformed_pyproject_with_the_section_is_refused(
        self, project: Project
    ) -> None:
        project.write("pyproject.toml", "[tool.protean]\nidentity_type =\n")
        identity = read_domain_identity(project.root)
        assert identity.identity_type is None
        assert identity.error is not None
        assert identity.error.startswith("pyproject.toml: ")

    def test_unknown_identity_type_is_refused(self, project: Project) -> None:
        project.set_identity("serial")
        identity = read_domain_identity(project.root)
        assert identity.identity_type is None
        assert identity.error == (
            "domain.toml: `identity_type` is `serial`. "
            "Use `string`, `integer` or `uuid`."
        )


class TestAutoAnnotation:
    """An ``auto()`` field's annotation is checked against the identity type."""

    @pytest.mark.parametrize(
        ("identity_type", "accepted", "reported"),
        [
            (
                "string",
                '"str"',
                [("key", "int"), ("key", "UUID"), ("position", "int")],
            ),
            ("integer", '"int"', [("key", "str"), ("key", "TextId"), ("key", "UUID")]),
            ("uuid", '"uuid.UUID" or "str"', [("key", "int"), ("position", "int")]),
        ],
    )
    def test_mismatch_is_reported(
        self,
        project: Project,
        identity_type: str,
        accepted: str,
        reported: list[tuple[str, str]],
    ) -> None:
        project.set_identity(identity_type)
        project.copy(_FIXTURES / "auto_types.py")
        errors = _errors(project.check("auto_types.py"))
        assert sorted(errors) == sorted(
            f'"auto()" field "{name}" is annotated "{annotation}", and the domain\'s '
            f'identity_type is "{identity_type}". Annotate it {accepted}  [assignment]'
            for name, annotation in reported
        )

    def test_unknown_identity_type_skips_the_check(self, project: Project) -> None:
        project.set_identity("integer", "sales/domain.toml")
        project.set_identity("uuid", "stock/domain.toml")
        project.copy(_FIXTURES / "auto_types.py")
        assert project.check("auto_types.py") == []

    def test_mypy_without_the_plugin_accepts_every_annotation(
        self, project: Project
    ) -> None:
        project.write("mypy.ini", "[mypy]\nstrict = true\n")
        project.copy(_FIXTURES / "auto_types.py")
        assert project.check("auto_types.py") == []

    def test_pyright_accepts_every_annotation(self) -> None:
        assert _pyright_results(_FIXTURES / "auto_types.py")[0] == set()


_SHOP_FILES = ("items.py", "orders.py", "use.py", "ids.py")

_LINK_LINES = [
    'items.py:10: note: Revealed type is "ids.OrderId"',
    'items.py:11: note: Revealed type is "orders.Order"',
    'items.py:14: error: Unexpected keyword argument "order_id" for "OrderItem"  [call-arg]',
]


@pytest.fixture
def shop(project: Project) -> Project:
    """Put a parent and a child in two modules, where only the parent imports the other."""
    for name in _SHOP_FILES:
        project.copy(_SHOP / name)
    return project


class TestLinkAcrossModules:
    def test_child_that_does_not_import_its_parent(self, shop: Project) -> None:
        for _ in range(2):
            lines = shop.check("items.py", "orders.py", cache=True)
            assert lines == sorted(_LINK_LINES)

    def test_child_that_imports_its_parent(self, shop: Project) -> None:
        shop.copy(_SHOP / "items_with_import.py", "items.py")
        for _ in range(2):
            lines = shop.check("items.py", "orders.py", cache=True)
            assert _revealed(lines) == ["ids.OrderId", "orders.Order"]
            assert _errors(lines) == [
                'Unexpected keyword argument "order_id" for "OrderItem"  [call-arg]'
            ]

    def test_run_that_names_only_the_child(self, shop: Project) -> None:
        assert shop.check("items.py") == sorted(_LINK_LINES)

    def test_module_that_reads_both_ends(self, shop: Project) -> None:
        lines = shop.check("use.py")
        assert _revealed([line for line in lines if "use.py" in line]) == [
            "ids.OrderId"
        ]
        assert _errors([line for line in lines if "use.py" in line]) == [
            (
                'Argument "order_id" to "Order" has incompatible type "CustomerId"; '
                'expected "OrderId"  [arg-type]'
            ),
            (
                "Incompatible types in assignment (expression has type "
                '"CustomerId", variable has type "OrderId")  [assignment]'
            ),
        ]


# Each edit changes one file, and the modules that depend on it must follow.
_EDITS = {
    "the shared type": ("ids.py", "type OrderId = str", "type OrderId = int"),
    "the shared type to a union": (
        "ids.py",
        "type OrderId = str",
        "type OrderId = str | int",
    ),
    "the parent's identifier": ("orders.py", "OrderId", "CustomerId"),
    "the link's name": (
        "orders.py",
        "default_factory=list",
        'default_factory=list, via="key"',
    ),
    "the parent's child field": (
        "orders.py",
        "items: list",
        "lines: dict[str, int] # ",
    ),
    "the child alone": ("items.py", "sku: str", "sku: str\n    size: int = 0"),
}


class TestRecheckAfterAnEdit:
    """A run with a cache or a daemon gives the result of a fresh run."""

    def test_cached_run_and_daemon(self, shop: Project) -> None:
        dmypy = [sys.executable, "-m", "mypy.dmypy", "--status-file", "dmypy.json"]

        def check_with_daemon() -> list[str]:
            result = subprocess.run(
                [*dmypy, "run", "--", *_SHOP_FILES],
                capture_output=True,
                text=True,
                cwd=shop.root,
                timeout=300,
                check=False,
            )
            assert "Traceback" not in result.stdout + result.stderr
            return _readable(result.stdout, shop.root)

        try:
            original = check_with_daemon()
            assert set(_LINK_LINES) <= set(original)
            assert shop.check(*_SHOP_FILES, cache=True) == original
            for edit, (name, old, new) in _EDITS.items():
                source = (shop.root / name).read_text()
                shop.edit_file(name, old, new)
                fresh = shop.check(*_SHOP_FILES)
                assert fresh != original, edit
                assert shop.check(*_SHOP_FILES, cache=True) == fresh, edit
                assert check_with_daemon() == fresh, edit
                (shop.root / name).write_text(source)
                assert shop.check(*_SHOP_FILES, cache=True) == original, edit
                assert check_with_daemon() == original, edit
        finally:
            subprocess.run(
                [*dmypy, "kill"],
                capture_output=True,
                cwd=shop.root,
                timeout=60,
                check=False,
            )

    def test_cached_run_after_a_config_change(self, identity_project: Project) -> None:
        def revealed() -> list[str]:
            return _revealed(identity_project.check("identity.py", cache=True))

        assert revealed() == ["str", "str"]
        identity_project.set_identity("integer")
        assert revealed() == ["int", "int"]
        identity_project.set_identity("uuid", "sales/domain.toml")
        assert revealed() == ["Any", "Any"]


class TestParentModules:
    """The index from a child's module to its parents' modules, read with no mypy run."""

    def _parents(self, project: Project, module: str) -> list[str]:
        path = project.root / f"{module.replace('.', '/')}.py"
        return ParentModules(project.root, Options()).of(module, str(path))

    def test_child_gives_its_parents_module(self, shop: Project) -> None:
        assert self._parents(shop, "items") == ["orders"]

    def test_parent_has_no_parent_module(self, shop: Project) -> None:
        assert self._parents(shop, "orders") == []

    def test_file_known_under_another_path_has_none(self, shop: Project) -> None:
        parents = ParentModules(shop.root, Options())
        assert parents.of("items", str(shop.root / "elsewhere" / "items.py")) == []

    def test_file_that_does_not_parse_is_skipped(self, shop: Project) -> None:
        shop.edit_file(
            "orders.py", "class Order(Aggregate):", "class Order(Aggregate) (:"
        )
        assert self._parents(shop, "items") == []

    def test_file_that_is_not_text_is_skipped(self, shop: Project) -> None:
        (shop.root / "binary.py").write_bytes(b"\xff\xfe class Order(Aggregate):")
        assert self._parents(shop, "items") == ["orders"]

    def test_folder_that_is_no_package_name_is_skipped(self, shop: Project) -> None:
        shop.write("old-shop/__init__.py", "")
        shop.write("old-shop/orders.py", "")
        assert self._parents(shop, "items") == ["orders"]

    def test_parent_with_a_base_from_another_package(self, shop: Project) -> None:
        shop.edit_file(
            "orders.py",
            "from protean import Aggregate",
            "from library import Aggregate",
        )
        assert self._parents(shop, "items") == ["orders"]

    def test_annotation_that_does_not_parse_is_skipped(self, shop: Project) -> None:
        shop.edit_file("orders.py", 'list["OrderItem"]', '"Order Item"')
        assert self._parents(shop, "items") == []

    def test_parent_with_a_generic_base(self, shop: Project) -> None:
        shop.edit_file(
            "orders.py", "class Order(Aggregate):", "class Order(Aggregate[str]):"
        )
        assert self._parents(shop, "items") == ["orders"]

    @pytest.mark.parametrize("name", ["single", "nested", "renamed", "inherited"])
    def test_forms_of_a_parent(self, project: Project, name: str) -> None:
        shutil.copytree(
            _FIXTURES / "parent_forms",
            project.root / "parent_forms",
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        found = self._parents(project, f"parent_forms.{name}_child")
        assert f"parent_forms.{name}_parent" in found

    def test_value_object_element_has_no_parent_module(self, project: Project) -> None:
        shutil.copytree(
            _FIXTURES / "parent_forms",
            project.root / "parent_forms",
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        assert self._parents(project, "parent_forms.money") == []
