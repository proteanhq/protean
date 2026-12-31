import os
import shutil
import sys
from pathlib import Path
from types import ModuleType

import pytest

from protean import Domain
from protean.cli import NoDomainException
from protean.utils.domain_discovery import (
    _find_module_paths,
    _find_top_level_name,
    derive_domain,
    find_domain_in_module,
    locate_domain,
    prepare_import,
)
from tests.shared import change_working_directory_to

DOMAINS = Path(__file__).parent / "domains"


def test_find_domain_in_module():
    class Module:
        domain = Domain(name="name")

    assert find_domain_in_module(Module) == Module.domain

    class Module:
        subdomain = Domain(name="name")

    assert find_domain_in_module(Module) == Module.subdomain

    class Module:
        my_domain = Domain(name="name")

    assert find_domain_in_module(Module) == Module.my_domain

    class Module:
        pass

    with pytest.raises(NoDomainException):
        find_domain_in_module(Module)

    class Module:
        my_domain1 = Domain(name="name1")
        my_domain2 = Domain(name="name2")

    with pytest.raises(NoDomainException):
        find_domain_in_module(Module)

    class Module:
        foo = "bar"

    with pytest.raises(NoDomainException):
        find_domain_in_module(Module)


class TestDomainLoading:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()

        yield

        sys.path[:] = original_path
        os.chdir(cwd)

    def test_loading_domain_named_as_domain(self):
        change_working_directory_to("test1")

        domain = derive_domain("basic")
        assert domain is not None
        assert domain.name == "BASIC"

    def test_loading_domain_under_directory(self):
        change_working_directory_to("test2")

        domain = derive_domain("src/folder")
        assert domain is not None
        assert domain.name == "FOLDER"

    def test_loading_domain_from_module(self):
        change_working_directory_to("test3")

        domain = derive_domain("nested.web")
        assert domain is not None
        assert domain.name == "WEB"

    def test_loading_domain_from_instance(self):
        change_working_directory_to("test4")

        domain = derive_domain("instance:dom2")
        assert domain is not None
        assert domain.name == "INSTANCE"

    def test_loading_domain_from_invalid_module(self):
        change_working_directory_to("test5")

        with pytest.raises(NoDomainException):
            derive_domain("dummy")

    def test_loading_domain_with_attribute_name_as_domain(self):
        change_working_directory_to("test1")

        domain = derive_domain("basic")
        assert domain is not None
        assert domain.name == "BASIC"

    def test_loading_domain_with_attribute_name_as_subdomain(self):
        change_working_directory_to("test12")

        domain = derive_domain("foo12")
        assert domain is not None
        assert domain.name == "TEST12"


class TestPrepareImport:
    @pytest.fixture(autouse=True)
    def restore_sys_path(self, monkeypatch):
        """Give each test its own copy of `sys.path`, which `prepare_import` edits."""
        monkeypatch.setattr(sys, "path", [*sys.path])

    def test_current_directory_resolves_to_domain_module(self, tmp_path, monkeypatch):
        (tmp_path / "domain.py").write_text("# domain file\n")
        monkeypatch.chdir(tmp_path)

        assert prepare_import(".") == "domain"

    def test_current_directory_resolves_to_subdomain_module(
        self, tmp_path, monkeypatch
    ):
        (tmp_path / "subdomain.py").write_text("# subdomain file\n")
        monkeypatch.chdir(tmp_path)

        assert prepare_import(".") == "subdomain"

    def test_package_init_file_resolves_to_package_name(self, tmp_path):
        package_dir = tmp_path / "mypackage"
        package_dir.mkdir()
        init_file = package_dir / "__init__.py"
        init_file.write_text("# init file\n")

        assert prepare_import(str(init_file)) == "mypackage"


class TestFindModulePaths:
    @pytest.fixture(autouse=True)
    def isolate_discovery(self, monkeypatch):
        """Give each test its own `sys.path` and no `PROTEAN_DOMAIN`."""
        monkeypatch.setattr(sys, "path", [*sys.path])
        monkeypatch.delenv("PROTEAN_DOMAIN", raising=False)

    def test_top_level_module_gives_its_file(self, tmp_path):
        module = tmp_path / "roots_module_2860.py"
        module.write_text("raise RuntimeError\n")

        assert _find_module_paths(f"{module}:domain") == [
            (module.resolve(), module.resolve())
        ]
        assert "roots_module_2860" not in sys.modules

    @pytest.mark.parametrize("form", ["path", "module string"])
    def test_subpackage_module_gives_its_path_without_an_import(self, tmp_path, form):
        package = tmp_path / "roots_package_2860"
        subpackage = package / "sales"
        subpackage.mkdir(parents=True)
        (package / "__init__.py").write_text("raise RuntimeError\n")
        (subpackage / "__init__.py").write_text("")
        (subpackage / "domain.py").write_text("")
        sys.path.append(str(tmp_path))
        domain_path = (
            f"{subpackage / 'domain.py'}:domain"
            if form == "path"
            else "roots_package_2860.sales.domain:domain"
        )

        assert _find_module_paths(domain_path) == [
            (package.resolve(), subpackage.resolve() / "domain")
        ]
        assert "roots_package_2860" not in sys.modules

    def test_namespace_package_gives_a_path_in_every_folder(self, tmp_path):
        folders = [tmp_path / part / "roots_namespace_2860" for part in ("a", "b")]
        for folder in folders:
            folder.mkdir(parents=True)
            sys.path.append(str(folder.parent))

        paths = _find_module_paths("roots_namespace_2860.sales.domain:domain")

        assert paths == [
            (folder.resolve(), folder.resolve() / "sales" / "domain")
            for folder in folders
        ]

    def test_loaded_package_without_a_spec_gives_its_path(self, tmp_path, monkeypatch):
        folder = tmp_path / "roots_loaded_2860"
        package = ModuleType("roots_loaded_2860")
        package.__path__ = [str(folder)]
        monkeypatch.setitem(sys.modules, "roots_loaded_2860", package)

        paths = _find_module_paths("roots_loaded_2860.domain:domain")

        assert paths == [(folder.resolve(), folder.resolve() / "domain")]

    def test_protean_domain_wins_over_the_path(self, tmp_path, monkeypatch):
        selected = tmp_path / "roots_selected_2860.py"
        ignored = tmp_path / "roots_ignored_2860.py"
        selected.write_text("")
        ignored.write_text("")
        monkeypatch.setenv("PROTEAN_DOMAIN", f"{selected}:domain")

        assert _find_module_paths(f"{ignored}:domain") == [
            (selected.resolve(), selected.resolve())
        ]

    @pytest.mark.parametrize(
        "domain_path",
        [
            "roots_missing_2860.domain:domain",
            "/:domain",
            "null\0character",
            "sys:domain",
            "",
        ],
    )
    def test_path_without_a_source_file_gives_no_path(self, domain_path):
        assert _find_module_paths(domain_path) == []


class TestFindTopLevelName:
    @pytest.fixture(autouse=True)
    def isolate_discovery(self, monkeypatch):
        """Give each test its own `sys.path` and no `PROTEAN_DOMAIN`."""
        monkeypatch.setattr(sys, "path", [*sys.path])
        monkeypatch.delenv("PROTEAN_DOMAIN", raising=False)

    def test_module_string_gives_its_first_part_without_an_import(self, tmp_path):
        package = tmp_path / "top_level_3150"
        package.mkdir()
        (package / "__init__.py").write_text("raise RuntimeError\n")
        sys.path.append(str(tmp_path))

        name = _find_top_level_name("top_level_3150.sales.domain:domain")

        assert name == "top_level_3150"
        assert "top_level_3150" not in sys.modules

    def test_symlinked_package_gives_the_name_it_imports_under(
        self, tmp_path, monkeypatch
    ):
        target = tmp_path / "target_3150"
        target.mkdir()
        (target / "__init__.py").write_text("")
        (tmp_path / "linked_3150").symlink_to(target)
        monkeypatch.chdir(tmp_path)

        assert _find_top_level_name("linked_3150.domain:domain") == "linked_3150"

    def test_file_path_gives_the_outermost_package(self, tmp_path):
        subpackage = tmp_path / "file_path_3150" / "sales"
        subpackage.mkdir(parents=True)
        (subpackage.parent / "__init__.py").write_text("")
        (subpackage / "__init__.py").write_text("")

        name = _find_top_level_name(f"{subpackage / 'domain.py'}:domain")

        assert name == "file_path_3150"

    def test_protean_domain_wins_over_the_path(self, monkeypatch):
        monkeypatch.setenv("PROTEAN_DOMAIN", "selected_3150.domain:domain")

        assert _find_top_level_name("ignored_3150.domain:domain") == "selected_3150"

    @pytest.mark.parametrize("domain_path", ["", "null\0character"])
    def test_path_without_a_module_name_gives_none(self, domain_path):
        assert _find_top_level_name(domain_path) is None


class TestLocateDomain:
    def test_import_error_inside_module_raises_no_domain_exception(
        self, tmp_path, monkeypatch
    ):
        (tmp_path / "nested_error_module.py").write_text(
            "import nonexistent_dependency\n"
        )
        monkeypatch.syspath_prepend(str(tmp_path))
        monkeypatch.delitem(sys.modules, "nested_error_module", raising=False)

        with pytest.raises(NoDomainException) as exc_info:
            locate_domain("nested_error_module", None)

        message = str(exc_info.value)
        assert message.startswith(
            "While importing 'nested_error_module', an ImportError was raised:\n\n"
        )
        assert "No module named 'nonexistent_dependency'" in message

    def test_missing_module_returns_none_when_not_required(self):
        result = locate_domain(
            "definitely_nonexistent_module_12345", None, raise_if_not_found=False
        )

        assert result is None


class TestDeriveDomainWithoutPath:
    @pytest.fixture(autouse=True)
    def project_dir(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        monkeypatch.delenv("PROTEAN_DOMAIN", raising=False)
        monkeypatch.setattr(sys, "path", [*sys.path])
        for module_name in ("domain", "subdomain"):
            monkeypatch.delitem(sys.modules, module_name, raising=False)
        yield tmp_path
        for module_name in ("domain", "subdomain"):
            sys.modules.pop(module_name, None)

    def test_returns_domain_defined_in_domain_py(self, project_dir):
        shutil.copyfile(DOMAINS / "fallback.py", project_dir / "domain.py")

        domain = derive_domain(None)

        assert isinstance(domain, Domain)
        assert domain.name == "Fallback"

    def test_returns_domain_defined_in_subdomain_py(self, project_dir):
        shutil.copyfile(DOMAINS / "subdomain_only.py", project_dir / "subdomain.py")

        domain = derive_domain(None)

        assert isinstance(domain, Domain)
        assert domain.name == "Sub"

    def test_returns_none_when_no_domain_py_exists(self):
        assert derive_domain(None) is None


_DOMAIN_SOURCE = "from protean import Domain\ndomain = Domain(name={name!r})\n"


_TEST_PACKAGES = {"srcdemo", "srca", "srcb", "domain", "subdomain"}


class TestDeriveDomainFromSrcLayout:
    @pytest.fixture(autouse=True)
    def project_dir(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        monkeypatch.delenv("PROTEAN_DOMAIN", raising=False)
        monkeypatch.setattr(sys, "path", [*sys.path])
        for module_name in self._test_modules():
            monkeypatch.delitem(sys.modules, module_name)
        yield tmp_path
        # Pop directly: `monkeypatch.delitem` here would record these modules
        # and put them back into `sys.modules` at monkeypatch teardown.
        for module_name in self._test_modules():
            sys.modules.pop(module_name, None)

    @staticmethod
    def _test_modules() -> list[str]:
        return [
            module_name
            for module_name in sys.modules
            if module_name.split(".")[0] in _TEST_PACKAGES
        ]

    @staticmethod
    def _write_package(root: Path, package: str, filename: str, name: str) -> None:
        package_dir = root / "src" / package
        package_dir.mkdir(parents=True)
        (package_dir / "__init__.py").write_text("")
        (package_dir / filename).write_text(_DOMAIN_SOURCE.format(name=name))

    @pytest.mark.parametrize("domain_path", [".", None], ids=["dot", "no path"])
    def test_loads_the_one_domain_under_src(self, project_dir, domain_path):
        self._write_package(project_dir, "srcdemo", "domain.py", "Src")

        domain = derive_domain(domain_path)

        assert isinstance(domain, Domain)
        assert domain.name == "Src"
        assert sys.modules["srcdemo.domain"].domain is domain

    @pytest.mark.parametrize("domain_path", [".", None], ids=["dot", "no path"])
    def test_more_than_one_domain_under_src_is_an_error(self, project_dir, domain_path):
        self._write_package(project_dir, "srca", "domain.py", "A")
        self._write_package(project_dir, "srcb", "domain.py", "B")

        with pytest.raises(NoDomainException) as exc_info:
            derive_domain(domain_path)

        listed = ", ".join(
            os.path.join("src", package, "domain.py") for package in ("srca", "srcb")
        )
        assert str(exc_info.value) == (
            f"Found more than one domain under 'src': {listed}."
            " Pass --domain to choose one."
        )

    @pytest.mark.parametrize("domain_path", [".", None], ids=["dot", "no path"])
    def test_more_than_one_subdomain_under_src_is_an_error(
        self, project_dir, domain_path
    ):
        self._write_package(project_dir, "srca", "subdomain.py", "A")
        self._write_package(project_dir, "srcb", "subdomain.py", "B")

        with pytest.raises(NoDomainException) as exc_info:
            derive_domain(domain_path)

        listed = ", ".join(
            os.path.join("src", package, "subdomain.py") for package in ("srca", "srcb")
        )
        assert str(exc_info.value) == (
            f"Found more than one domain under 'src': {listed}."
            " Pass --domain to choose one."
        )

    @pytest.mark.parametrize("domain_path", [".", None], ids=["dot", "no path"])
    def test_top_level_domain_wins_over_src(self, project_dir, domain_path):
        (project_dir / "domain.py").write_text(_DOMAIN_SOURCE.format(name="Top"))
        self._write_package(project_dir, "srcdemo", "domain.py", "Src")

        domain = derive_domain(domain_path)

        assert domain is not None
        assert domain.name == "Top"

    @pytest.mark.parametrize("domain_path", [".", None], ids=["dot", "no path"])
    def test_loads_a_subdomain_under_src(self, project_dir, domain_path):
        self._write_package(project_dir, "srcdemo", "subdomain.py", "Sub")

        domain = derive_domain(domain_path)

        assert domain is not None
        assert domain.name == "Sub"

    @pytest.mark.parametrize("domain_path", [".", None], ids=["dot", "no path"])
    def test_domain_under_src_wins_over_subdomain_under_src(
        self, project_dir, domain_path
    ):
        self._write_package(project_dir, "srca", "domain.py", "A")
        self._write_package(project_dir, "srcb", "subdomain.py", "B")

        domain = derive_domain(domain_path)

        assert domain is not None
        assert domain.name == "A"

    def test_explicit_path_is_not_redirected_to_src(self, project_dir):
        self._write_package(project_dir, "srcdemo", "domain.py", "Src")

        with pytest.raises(NoDomainException, match="Could not import 'missing_pkg'"):
            derive_domain("missing_pkg")

    def test_protean_domain_is_not_redirected_to_src(self, project_dir, monkeypatch):
        self._write_package(project_dir, "srcdemo", "domain.py", "Src")
        monkeypatch.setenv("PROTEAN_DOMAIN", "missing_pkg")

        with pytest.raises(NoDomainException, match="Could not import 'missing_pkg'"):
            derive_domain(None)

    def test_symlinked_src_package_loads_the_same_with_no_path_and_dot(
        self, project_dir, tmp_path_factory
    ):
        """A `src/<package>` symlink imports under its `src` name.

        The symlink points at a package nested inside another package.
        """
        libs = tmp_path_factory.mktemp("elsewhere") / "libs"
        (libs / "srcdemo").mkdir(parents=True)
        (libs / "__init__.py").write_text("")
        (libs / "srcdemo" / "__init__.py").write_text("")
        (libs / "srcdemo" / "domain.py").write_text(_DOMAIN_SOURCE.format(name="Link"))
        (project_dir / "src").mkdir()
        (project_dir / "src" / "srcdemo").symlink_to(libs / "srcdemo")

        domain = derive_domain(None)

        assert domain is not None
        assert domain.name == "Link"
        assert sys.modules["srcdemo.domain"].domain is domain

    def test_broken_symlink_under_src_is_ignored(self, project_dir):
        package_dir = project_dir / "src" / "srcdemo"
        package_dir.mkdir(parents=True)
        (package_dir / "__init__.py").write_text("")
        (package_dir / "domain.py").symlink_to(project_dir / "missing.py")

        assert derive_domain(None) is None

    def test_empty_src_with_no_path_returns_none(self, project_dir):
        (project_dir / "src").mkdir()

        assert derive_domain(None) is None

    def test_prepare_import_puts_src_on_the_path(self, project_dir):
        self._write_package(project_dir, "srcdemo", "domain.py", "Src")

        assert prepare_import(".") == "srcdemo.domain"
        assert sys.path[0] == os.path.realpath(project_dir / "src")

    def test_top_level_domain_package_wins_over_src_with_no_path(self, project_dir):
        (project_dir / "domain").mkdir()
        (project_dir / "domain" / "__init__.py").write_text(
            _DOMAIN_SOURCE.format(name="Package")
        )
        self._write_package(project_dir, "srcdemo", "domain.py", "Src")

        domain = derive_domain(None)

        assert domain is not None
        assert domain.name == "Package"

    def test_dot_loads_a_top_level_domain_package(self, project_dir):
        (project_dir / "domain").mkdir()
        (project_dir / "domain" / "__init__.py").write_text(
            _DOMAIN_SOURCE.format(name="Package")
        )

        domain = derive_domain(".")

        assert domain is not None
        assert domain.name == "Package"

    def test_top_level_subdomain_package_wins_over_src_with_no_path(self, project_dir):
        (project_dir / "subdomain").mkdir()
        (project_dir / "subdomain" / "__init__.py").write_text(
            _DOMAIN_SOURCE.format(name="SubPackage")
        )
        self._write_package(project_dir, "srcdemo", "domain.py", "Src")

        domain = derive_domain(None)

        assert domain is not None
        assert domain.name == "SubPackage"

    def test_folder_without_init_is_not_a_package(self, project_dir):
        (project_dir / "domain").mkdir()
        self._write_package(project_dir, "srcdemo", "domain.py", "Src")

        domain = derive_domain(".")

        assert domain is not None
        assert domain.name == "Src"
