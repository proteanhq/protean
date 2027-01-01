"""The mypy plugin in a project folder of its own, with a config file, a cache or a daemon.

Each test copies fixtures into ``tmp_path``, because the plugin reads the domain's
config file and looks for child entities from the folder of mypy's config file.
"""

import gc
import os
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
        return self.run_mypy(
            "--config-file",
            str(self.root / "mypy.ini"),
            *(str(self.root / file) for file in files),
            cache=cache,
        )

    def run_mypy(self, *arguments: str, cache: bool = False) -> list[str]:
        """Run mypy from the working directory, and return each line that it prints."""
        cache_dir = str(self.root / ".cache") if cache else "/dev/null"
        stdout, stderr, status = mypy_api.run(
            ["--cache-dir", cache_dir, "--no-error-summary", *arguments]
        )
        # mypy moves each build to the oldest generation, which Python seldom
        # collects, so the builds of earlier runs would fill the memory.
        gc.collect()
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
        identity_project.set_identity("serial")
        expected = [
            (
                "identity.py:7: error: Cannot read the domain's identity_type from "
                "domain.toml: `identity_type` is `serial`. Use `string`, `integer` or "
                "`uuid`.  [misc]"
            ),
            'identity.py:21: note: Revealed type is "Any"',
            'identity.py:22: note: Revealed type is "Any"',
        ]
        for _ in range(2):
            assert identity_project.check("identity.py", cache=True) == sorted(expected)

    def test_refused_file_is_reported_when_a_run_leaves_out_the_first_report(
        self, identity_project: Project
    ) -> None:
        identity_project.copy(_FIXTURES / "identity.py", "later.py")
        identity_project.set_identity("serial")
        for files in (["identity.py", "later.py"], ["identity.py"], ["later.py"]):
            lines = identity_project.check(*files, cache=True)
            assert len(_errors(lines)) == 1

    def test_refused_file_is_reported_past_a_module_that_hides_errors(
        self, identity_project: Project
    ) -> None:
        source = (identity_project.root / "identity.py").read_text()
        identity_project.write("identity.py", f"# mypy: ignore-errors\n{source}")
        identity_project.copy(_FIXTURES / "identity.py", "later.py")
        identity_project.set_identity("serial")
        lines = identity_project.check("identity.py", "later.py")
        reports = [line for line in lines if "Cannot read" in line]
        assert [report.split(": error:")[0] for report in reports] == ["later.py:7"]

    def test_refused_file_is_reported_past_a_line_that_hides_errors(
        self, identity_project: Project
    ) -> None:
        header = "class Order(Aggregate):"
        identity_project.edit_file(
            "identity.py", header, f"{header}  # type: ignore[misc]"
        )
        identity_project.set_identity("serial")
        lines = identity_project.check("identity.py")
        reports = [line for line in lines if "Cannot read" in line]
        assert [report.split(": error:")[0] for report in reports] == ["identity.py:12"]

    def test_own_file_wins_over_the_folder_above(
        self, identity_project: Project
    ) -> None:
        identity_project.set_identity("integer")
        identity_project.set_identity("uuid", "../domain.toml")
        assert _revealed(identity_project.check("identity.py")) == ["int", "int"]

    def test_virtual_environments_are_skipped(self, identity_project: Project) -> None:
        identity_project.set_identity("integer", ".venv/domain.toml")
        identity_project.set_identity("integer", "env/lib/domain.toml")
        identity_project.write("env/pyvenv.cfg", "")
        assert _revealed(identity_project.check("identity.py")) == ["str", "str"]

    @pytest.mark.parametrize(
        ("name", "text"),
        [
            ("domain.toml", '[databases.default]\ndatabase_uri = "${UNSET_VAR}"\n'),
            ("domain.toml", 'database_uri = "${UNSET_VAR}"\n'),
            ("pyproject.toml", '[tool.protean]\ndatabase_uri = "${UNSET_VAR}"\n'),
        ],
    )
    def test_refused_file_in_a_subfolder_gives_any_and_no_error(
        self,
        identity_project: Project,
        name: str,
        text: str,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.delenv("UNSET_VAR", raising=False)
        identity_project.write(f"sales/{name}", text)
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

    @pytest.mark.parametrize(
        "text",
        [
            "[tool.protean]\nsize = " + "9" * 5000 + "\n",
            "[ tool . protean ]\nidentity_type =\n",
            '["tool"."protean"]\nidentity_type =\n',
        ],
    )
    def test_pyproject_that_python_cannot_read_is_refused(
        self, project: Project, text: str
    ) -> None:
        project.write("pyproject.toml", text)
        identity = read_domain_identity(project.root)
        assert identity.sources == {"pyproject.toml": "unreadable"}
        assert identity.identity_type is None

    @pytest.mark.skipif(
        sys.platform == "win32" or os.geteuid() == 0,
        reason="the user can open every file",
    )
    def test_pyproject_that_cannot_be_opened_is_refused(self, project: Project) -> None:
        project.write("sales/pyproject.toml", "[tool.protean]\n")
        (project.root / "sales" / "pyproject.toml").chmod(0)
        identity = read_domain_identity(project.root)
        assert identity.sources == {"sales/pyproject.toml": "unreadable"}

    @pytest.mark.parametrize("name", ["domain.toml", "pyproject.toml"])
    def test_link_to_a_missing_file_is_no_config_file(
        self, project: Project, name: str
    ) -> None:
        project.write("sales/notes.txt", "")
        (project.root / "sales" / name).symlink_to("missing.toml")
        project.set_identity("integer")
        sources = read_domain_identity(project.root).sources
        assert sources == {"domain.toml": "integer"}

    @pytest.mark.skipif(
        sys.platform != "linux", reason="other systems refuse the folder name"
    )
    def test_folder_name_that_is_not_utf_8_can_be_cached(
        self, project: Project
    ) -> None:
        project.set_identity("integer", os.fsdecode(b"sales\xff/domain.toml"))
        sources = read_domain_identity(project.root).sources
        assert sources == {"sales\\udcff/domain.toml": "integer"}

    @pytest.mark.parametrize(
        ("value", "shown"),
        [('["string"]', "['string']"), ('{name = "string"}', "{'name': 'string'}")],
    )
    def test_identity_type_that_is_no_text_is_refused(
        self, project: Project, value: str, shown: str
    ) -> None:
        project.write("domain.toml", f"identity_type = {value}\n")
        identity = read_domain_identity(project.root)
        assert identity.identity_type is None
        assert identity.error == (
            f"domain.toml: `identity_type` is `{shown}`. "
            "Use `string`, `integer` or `uuid`."
        )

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

    @pytest.mark.parametrize(
        ("identity_type", "expected"),
        [
            (
                "string",
                [
                    (16, "position", "int", '"str"'),
                    (23, "position", "int", '"str"'),
                    (31, "code", "str | None", '"str"'),
                ],
            ),
            ("integer", [(31, "code", "str | None", '"int"')]),
            (
                "uuid",
                [
                    (16, "position", "int", '"uuid.UUID" or "str"'),
                    (23, "position", "int", '"uuid.UUID" or "str"'),
                    (31, "code", "str | None", '"uuid.UUID" or "str"'),
                ],
            ),
        ],
    )
    def test_field_of_an_abstract_class_is_checked_on_its_first_concrete_class(
        self,
        project: Project,
        identity_type: str,
        expected: list[tuple[int, str, str, str]],
    ) -> None:
        """An abstract class takes the annotation of each identity type, and no other."""
        project.set_identity(identity_type)
        project.copy(_FIXTURES / "auto_inherited.py")
        every_type = '"str" or "int" or "uuid.UUID"'
        rows = [*expected, (27, "ratio", "float", every_type)]
        assert project.check("auto_inherited.py") == sorted(
            f'auto_inherited.py:{line}: error: "auto()" field "{name}" is annotated '
            f'"{annotation}", and the domain\'s identity_type is "{identity_type}". '
            f"Annotate it {accepted}  [assignment]"
            for line, name, annotation, accepted in rows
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


# Each form has a child and a parent module in ``parent_forms``.
_PARENT_FORMS = (
    "aliased",
    "branched",
    "contained",
    "guarded",
    "inherited",
    "nested",
    "renamed",
    "single",
    "starred",
    "switched",
    "united",
    "wrapped",
)


@pytest.fixture
def parent_forms(project: Project) -> Project:
    shutil.copytree(
        _FIXTURES / "parent_forms",
        project.root / "parent_forms",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    return project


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


class TestLinkInOtherLayouts:
    """The link does not depend on where mypy runs or on how it names the files."""

    def test_run_from_a_subfolder(
        self, shop: Project, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        shop.write("tools/notes.txt", "")
        monkeypatch.chdir(shop.root / "tools")
        lines = shop.run_mypy("--config-file", "../mypy.ini", "../items.py")
        assert [line.removeprefix("../") for line in lines] == sorted(_LINK_LINES)

    def test_identity_type_from_a_subfolder(
        self, identity_project: Project, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        identity_project.write("tools/notes.txt", "")
        identity_project.set_identity("uuid", "../../domain.toml")
        monkeypatch.chdir(identity_project.root / "tools")
        lines = identity_project.run_mypy(
            "--config-file", "../mypy.ini", "../identity.py"
        )
        assert _revealed(lines) == ["uuid.UUID", "uuid.UUID"]

    def test_package_with_no_init_file(self, project: Project) -> None:
        for name in _SHOP_FILES:
            project.copy(_SHOP / name)
            project.write(f"store/{name}", (project.root / name).read_text())
            (project.root / name).unlink()
        for name in ("orders.py", "use.py"):
            source = (project.root / "store" / name).read_text()
            source = re.sub("from (ids|items|orders)", r"from .\1", source)
            project.write(f"store/{name}", source)
        for arguments in (["-p", "store"], ["-m", "store.items"]):
            lines = project.run_mypy("--config-file", "mypy.ini", *arguments)
            items = [line for line in lines if "items.py" in line]
            assert _revealed(items) == ["store.ids.OrderId", "store.orders.Order"]

    def test_parent_outside_the_config_folder_that_the_child_imports(
        self, shop: Project, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        shop.copy(_SHOP / "items_with_import.py", "items.py")
        shop.write("config/mypy.ini", _MYPY_CONFIG)
        lines = shop.run_mypy("--config-file", "config/mypy.ini", "items.py")
        assert _revealed(lines) == ["ids.OrderId", "orders.Order"]

    def test_two_source_folders_on_the_mypy_path(self, shop: Project) -> None:
        for name in ("items.py", "orders.py"):
            folder = name.removesuffix(".py")
            shop.write(f"{folder}/{name}", (shop.root / name).read_text())
            (shop.root / name).unlink()
        folders = [str(shop.root / folder) for folder in ("items", "orders")]
        shop.write("mypy.ini", f"{_MYPY_CONFIG}mypy_path = {':'.join(folders)}\n")
        assert shop.check("items/items.py") == sorted(
            f"items/{line}" for line in _LINK_LINES
        )

    def test_parent_that_mypy_cannot_find_adds_no_error(self, shop: Project) -> None:
        for name in ("items.py", "orders.py"):
            folder = name.removesuffix(".py")
            shop.write(f"{folder}/{name}", (shop.root / name).read_text())
            (shop.root / name).unlink()
        assert _errors(shop.check("items/items.py")) == [
            '"OrderItem" has no attribute "order_id"  [attr-defined]',
            '"OrderItem" has no attribute "order"  [attr-defined]',
            'Unexpected keyword argument "order_id" for "OrderItem"  [call-arg]',
        ]

    def test_each_form_of_a_parent(self, parent_forms: Project) -> None:
        """``read.py`` imports the child of each form and none of the parents."""
        lines = parent_forms.check("parent_forms/read.py")
        assert sorted(_revealed(lines)) == [
            f"parent_forms.{form}_parent.{form.title()}Parent"
            for form in sorted(_PARENT_FORMS)
        ]
        assert _errors(lines) == []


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
    "the parent with no identifier of its own": (
        "orders.py",
        "order_id: OrderId = auto(identifier=True)",
        "name: str = ''",
    ),
    "the parent's name": ("orders.py", "class Order(", "class Purchase("),
    "the parent to an abstract class": (
        "orders.py",
        "(Aggregate)",
        "(Aggregate, abstract=True)",
    ),
    "the child to an aggregate": ("items.py", "Entity", "Aggregate"),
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

    def test_via_changes_from_one_name_to_another(self, shop: Project) -> None:
        shop.edit_file(
            "orders.py", "default_factory=list", 'default_factory=list, via="key"'
        )
        shop.edit_file("items.py", "self.order_id", "self.key")
        first = shop.check(*_SHOP_FILES, cache=True)
        assert 'items.py:10: note: Revealed type is "ids.OrderId"' in first
        shop.edit_file("orders.py", 'via="key"', 'via="lock"')
        second = shop.check(*_SHOP_FILES, cache=True)
        assert (
            'items.py:10: error: "OrderItem" has no attribute "key"  [attr-defined]'
            in second
        )
        assert second == shop.check(*_SHOP_FILES)

    def test_cached_parent_with_two_links_to_one_child(self, shop: Project) -> None:
        shop.edit_file(
            "orders.py",
            "default_factory=list)",
            "default_factory=list)\n"
            '    spares: list["OrderItem"] = field(default_factory=list, via="spare_of")',
        )
        fresh = shop.check(*_SHOP_FILES, cache=True)
        assert set(_LINK_LINES) <= set(fresh)
        shop.edit_file("items.py", "self.order_id", "self.spare_of")
        edited = shop.check(*_SHOP_FILES, cache=True)
        assert 'items.py:10: note: Revealed type is "ids.OrderId"' in edited
        assert edited == shop.check(*_SHOP_FILES)

    def test_shared_type_whose_module_was_cached_on_its_own(
        self, shop: Project
    ) -> None:
        fresh = shop.check(*_SHOP_FILES)
        assert shop.check("ids.py", cache=True) == []
        assert shop.check(*_SHOP_FILES, cache=True) == fresh
        shop.edit_file("use.py", "from ids", "import orders\nfrom ids")
        edited = shop.check(*_SHOP_FILES, cache=True)
        assert edited == shop.check(*_SHOP_FILES)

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

    @pytest.mark.parametrize(
        "statement",
        ["Lines = list", "type Lines[T] = list[T]", "from lib import Lines"],
    )
    def test_container_with_another_name(self, shop: Project, statement: str) -> None:
        shop.edit_file(
            "orders.py",
            "class Order(Aggregate):",
            f"{statement}\nclass Order(Aggregate):",
        )
        shop.edit_file("orders.py", 'list["OrderItem"]', 'Lines["OrderItem"]')
        assert self._parents(shop, "items") == ["orders"]

    def test_two_statements_on_one_line(self, shop: Project) -> None:
        shop.edit_file("orders.py", "identifier=True)\n    ", "identifier=True); ")
        assert self._parents(shop, "items") == ["orders"]

    @pytest.mark.parametrize(
        ("first", "second"),
        [
            ("from old import Part", "from items import OrderItem as Part"),
            ("import old as stock", "import items as stock"),
            ("Part = Old", "Part = OrderItem"),
            ("Part = Old", "from items import OrderItem as Part"),
            ("from old import Part", "Part = OrderItem"),
            ("class Part: ...", "from items import OrderItem as Part"),
            ("from old import *", "from items import OrderItem as Part"),
        ],
    )
    @pytest.mark.parametrize("child_first", [True, False])
    def test_name_with_a_meaning_in_each_branch(
        self, shop: Project, first: str, second: str, child_first: bool
    ) -> None:
        shop.copy(_FIXTURES / "old_part.py", "old.py")
        if child_first:
            first, second = second, first
        shop.edit_file(
            "orders.py",
            "class Order(Aggregate):",
            f"if FLAG:\n    {first}\nelse:\n    {second}\n\n\nclass Order(Aggregate):",
        )
        written = "stock.OrderItem" if "stock" in first else "Part"
        shop.edit_file("orders.py", 'list["OrderItem"]', f'list["{written}"]')
        assert self._parents(shop, "items") == ["orders"]

    def test_name_that_stands_for_itself(self, shop: Project) -> None:
        shop.edit_file(
            "orders.py",
            "class Order(Aggregate):",
            "Base = Base.parent\nclass Order(Base, Aggregate):",
        )
        assert self._parents(shop, "items") == ["orders"]

    @pytest.mark.parametrize("name", _PARENT_FORMS)
    def test_forms_of_a_parent(self, parent_forms: Project, name: str) -> None:
        found = self._parents(parent_forms, f"parent_forms.{name}_child")
        assert f"parent_forms.{name}_parent" in found

    def test_value_object_element_has_no_parent_module(
        self, parent_forms: Project
    ) -> None:
        assert self._parents(parent_forms, "parent_forms.money") == []
