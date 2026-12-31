"""Unit tests for the tool functions that :mod:`protean.mcp.server` wraps.

The functions answer from the installed framework and import no MCP SDK. The
tests run them on a real fixture domain and on a scaffolded temporary project,
which are the same paths the server takes.
"""

import importlib.machinery
import importlib.util
import os
import py_compile
import re
import shutil
import sys
import sysconfig
import time
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest

from protean.dx import pack
from protean.mcp import tools
from tests.shared import module_unavailable

# A clean domain that passes every check (the one `protean check` tests use).
CLEAN_DOMAIN = "tests/support/domains/test19/domain19.py:domain"

DOMAINS = Path(__file__).parent / "domains"


def _write_project(root: Path, package: str = "myproj") -> Path:
    package_dir = root / "src" / package
    package_dir.mkdir(parents=True)
    (package_dir / "__init__.py").write_text("", encoding="utf-8")
    content = (DOMAINS / "myproj_domain.py").read_text(encoding="utf-8")
    if package != "myproj":
        content = content.replace("myproj", package)
    (package_dir / "domain.py").write_text(content, encoding="utf-8")
    shared = package_dir / "shared"
    shared.mkdir()
    (shared / "__init__.py").write_text("", encoding="utf-8")
    return root


@pytest.mark.no_test_domain
class TestReadTools:
    def test_check_returns_the_full_report(self):
        report = tools.check(CLEAN_DOMAIN)
        assert set(report) == {"domain", "status", "errors", "diagnostics", "counts"}
        assert report["status"] == "pass"
        assert report["errors"] == []

    def test_validate_reports_a_clean_domain_valid(self):
        result = tools.validate(CLEAN_DOMAIN)
        assert result["valid"] is True
        assert result["status"] == "pass"
        assert result["errors"] == []
        assert result["counts"]["errors"] == 0

    def test_validate_reports_an_error_level_diagnostic_invalid(self):
        result = tools.validate("tests/support/domains/test43/domain43.py:domain")
        assert result["valid"] is False
        assert result["status"] == "fail"
        # The diagnostic is no validator error, so ``errors`` stays empty.
        assert result["errors"] == []
        assert result["counts"]["errors"] == 1

    def test_introspect_returns_the_ir(self):
        ir = tools.introspect(CLEAN_DOMAIN)
        # The IR describes the domain topology under these keys, which stay fixed.
        for key in ("domain", "elements", "ir_version"):
            assert key in ir

    def test_a_missing_domain_raises_a_clean_error(self):
        with pytest.raises(tools.McpToolError, match="Error loading Protean domain"):
            tools.check("tests/support/domains/does_not_exist.py:domain")

    def test_a_broken_domain_module_surfaces_as_a_clean_error(self, tmp_path):
        # Importing a domain module with a syntax error raises SyntaxError
        # instead of NoDomainException. The caller still gets an McpToolError.
        # The server does not crash.
        bad = tmp_path / "bad_domain.py"
        bad.write_text("this is ! not valid python\n", encoding="utf-8")

        with pytest.raises(tools.McpToolError, match="Error loading Protean domain"):
            tools.check(str(bad))

    def test_read_tools_default_the_domain_path_to_the_working_directory(
        self, tmp_path, monkeypatch
    ):
        # With no `domain`, the read tools use the "." default of `protean
        # check`. The child process inherits the working directory, so discovery
        # finds the package the test changes into.
        package = tmp_path / "mcp_default_cwd_2726"
        package.mkdir()
        shutil.copyfile(
            "tests/support/domains/test19/domain19.py", package / "__init__.py"
        )
        monkeypatch.chdir(package)

        assert tools.check()["domain"] == "TEST19"

    @pytest.mark.parametrize("blank", ["", "   "])
    def test_an_empty_domain_path_is_rejected(self, blank):
        # An explicit empty or blank path is a caller error. Only an absent
        # (None) domain falls back to discovery.
        with pytest.raises(tools.McpToolError, match="domain path must not be empty"):
            tools.check(blank)

    def test_check_translates_a_prepare_failure(self, monkeypatch):
        # `check` prepares the domain, which imports the rest of its package. A
        # failure there reaches the caller as a clean McpToolError.
        def boom(self, *args, **kwargs):
            raise RuntimeError("prepare blew up")

        monkeypatch.setattr("protean.domain.Domain.check", boom)

        # A parent-side patch does not reach the child process, so the test calls
        # the function the child runs.
        with pytest.raises(tools.McpToolError, match="Error checking Protean domain"):
            tools._check_in_process(CLEAN_DOMAIN)

    @pytest.mark.parametrize("tool", [tools.check, tools.validate])
    def test_a_bad_lint_option_is_an_error(self, tool, tmp_path, monkeypatch):
        # A bad ``[lint]`` option must not read as a clean pass.
        (tmp_path / "domain.toml").write_text("[lint]\nrules = 5\n")
        module = tmp_path / f"mcp_bad_lint_{tool.__name__}.py"
        shutil.copyfile(DOMAINS / "bad_lint_domain.py", module)
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        with pytest.raises(tools.McpToolError, match=r"\[lint\]\.rules must be a list"):
            tool(f"{module.name}:domain")

    def test_introspect_translates_an_init_failure(self, monkeypatch):
        def boom(self, *args, **kwargs):
            raise RuntimeError("init blew up")

        monkeypatch.setattr("protean.domain.Domain.init", boom)

        with pytest.raises(
            tools.McpToolError, match="Error initialising Protean domain"
        ):
            tools._introspect_in_process(CLEAN_DOMAIN)

    def test_introspect_translates_a_to_ir_failure(self, monkeypatch):
        def boom(self, *args, **kwargs):
            raise RuntimeError("ir build blew up")

        monkeypatch.setattr("protean.domain.Domain.to_ir", boom)

        with pytest.raises(
            tools.McpToolError, match="Error introspecting Protean domain"
        ):
            tools._introspect_in_process(CLEAN_DOMAIN)


@pytest.mark.no_test_domain
class TestExplain:
    def test_explains_a_known_code(self):
        result = tools.explain("UNHANDLED_EVENT")
        assert result["code"] == "UNHANDLED_EVENT"
        assert result["category"]
        assert result["level"]
        assert result["meaning"]
        assert result["rationale"]
        assert result["fix"]
        assert result["kind"] in {"lint", "raise", "staleness"}
        assert "resolution" in result
        assert "teaching_skills" in result

    def test_teaching_skills_names_the_skill_that_teaches_the_code(self):
        result = tools.explain("AGGREGATE_TOO_LARGE")
        assert "split-aggregate" in result["teaching_skills"]

    def test_aggregate_too_large_meaning_describes_entities(self):
        result = tools.explain("AGGREGATE_TOO_LARGE")
        assert "entities" in result["meaning"]
        assert "field" not in result["meaning"].lower()

    def test_mutating_the_returned_list_does_not_poison_the_shared_cache(self):
        # pack.diagnostic_code_skills() caches its result with lru_cache, so
        # explain() copies the list before returning it. Otherwise a caller that
        # edits the result corrupts the cache. Every later explain() and
        # build_diagnostic() call then reads the edited list.
        result = tools.explain("AGGREGATE_TOO_LARGE")
        result["teaching_skills"].append("POISON")

        again = tools.explain("AGGREGATE_TOO_LARGE")
        assert "POISON" not in again["teaching_skills"]

    def test_teaching_skills_is_an_empty_list_for_a_code_no_skill_teaches(self):
        # No skill teaches DEPRECATED_FIELD. The code is on the DX pack's
        # coverage-guard exclusion list in tests/dx/test_diagnostic_codes.py.
        # explain() still returns the key with an empty list. build_diagnostic
        # omits the key for the same code.
        result = tools.explain("DEPRECATED_FIELD")
        assert result["teaching_skills"] == []

    def test_teaching_skills_degrades_to_empty_when_the_pack_is_stripped(
        self, monkeypatch
    ):
        def _stripped():
            raise FileNotFoundError("pack data stripped from the install")

        # Clear the cached reverse index around the monkeypatch, so neither a
        # prior test's real-pack cache leaks in here, nor this stripped-pack
        # answer leaks out to a later test.
        pack.diagnostic_code_skills.cache_clear()
        monkeypatch.setattr(pack, "pack_files", _stripped)

        try:
            result = tools.explain("AGGREGATE_TOO_LARGE")
        finally:
            pack.diagnostic_code_skills.cache_clear()

        assert result["teaching_skills"] == []

    def test_a_code_is_matched_case_insensitively(self):
        assert tools.explain("unhandled_event")["code"] == "UNHANDLED_EVENT"

    def test_an_unknown_code_raises_with_suggestions(self):
        with pytest.raises(tools.McpToolError) as exc:
            tools.explain("UNHANDLED_EVEN")
        message = str(exc.value)
        assert "Unknown diagnostic code" in message
        assert "UNHANDLED_EVENT" in message

    def test_explains_a_code_that_carries_a_resolution(self):
        # A deterministic command clears IR_STALE. explain() returns the command,
        # its args and its display text on the wire.
        result = tools.explain("IR_STALE")
        assert result["resolution"] is not None
        assert result["resolution"]["command"]
        assert result["resolution"]["display"]

    def test_explain_needs_no_mcp_sdk(self):
        # The tool logic needs only the framework. The SDK only moves the request
        # and the result.
        with module_unavailable("mcp"):
            result = tools.explain("UNHANDLED_EVENT")
        assert result["code"] == "UNHANDLED_EVENT"


class TestScaffold:
    def test_preview_writes_nothing(self, tmp_path):
        project = _write_project(tmp_path / "proj")

        def snapshot() -> dict[Path, bytes | None]:
            return {
                path: path.read_bytes() if path.is_file() else None
                for path in project.rglob("*")
            }

        before = snapshot()
        result = tools.scaffold("aggregate", "Order", project=str(project))

        assert result["applied"] is False
        assert "written" not in result
        assert len(result["files"]) > 0
        assert result["preview"]
        assert result["plan"]["operations"]
        assert snapshot() == before

    def test_preview_writes_the_class_form_with_no_decorator(self, tmp_path):
        project = _write_project(tmp_path / "proj")

        result = tools.scaffold("aggregate", "Order", project=str(project))

        contents = [
            op["content"]
            for op in result["plan"]["operations"]
            if op["kind"] == "create"
        ]
        assert contents
        for content in contents:
            assert re.search(r"^@\w+\.", content, re.MULTILINE) is None
            assert (
                re.search(r"\bBase(Aggregate|Command|Event|Projection)\b", content)
                is None
            )

    def test_preview_defaults_the_project_to_the_working_directory(
        self, tmp_path, monkeypatch
    ):
        project = _write_project(tmp_path / "proj")
        monkeypatch.chdir(project)

        result = tools.scaffold("aggregate", "Order")

        assert result["applied"] is False
        assert len(result["files"]) > 0

    def test_apply_writes_the_slice_on_consent(self, tmp_path):
        project = _write_project(tmp_path / "proj")

        result = tools.scaffold("aggregate", "Order", project=str(project), apply=True)

        assert result["applied"] is True
        assert len(result["written"]) > 0
        assert set(result["written"]) == set(result["files"])
        assert (project / "src" / "myproj" / "order").is_dir()

    def test_an_empty_project_path_is_rejected(self):
        with pytest.raises(tools.McpToolError, match="project path must not be empty"):
            tools.scaffold("aggregate", "Order", project="  ")

    def test_an_unsupported_element_raises(self, tmp_path):
        project = _write_project(tmp_path / "proj")

        with pytest.raises(tools.McpToolError, match="Unsupported element type"):
            tools.scaffold("widget", "Order", project=str(project))

    def test_apply_over_an_existing_slice_raises(self, tmp_path):
        # apply_plan only creates files. A second apply of the same slice targets
        # files that already exist. The ApplyError reaches the caller as a clean
        # McpToolError.
        project = _write_project(tmp_path / "proj")
        tools.scaffold("aggregate", "Order", project=str(project), apply=True)

        with pytest.raises(tools.McpToolError):
            tools.scaffold("aggregate", "Order", project=str(project), apply=True)


_NOISY_DOMAIN = (DOMAINS / "noisy_domain.py").read_text(encoding="utf-8")

_LINT_RULE = (DOMAINS / "lint_rule_prints.py").read_text(encoding="utf-8")


@pytest.mark.no_test_domain
class TestDomainOutputStaysOffStdout:
    """The domain loads in a child process that shares the parent's file descriptors.

    ``capfd`` captures at the descriptor level, so it sees what the child
    writes to stdout and stderr.
    """

    @pytest.mark.parametrize(
        ("tool", "module_name"),
        [
            (tools.introspect, "noisy_mcp_introspect_2103"),
            (tools.check, "noisy_mcp_check_2103"),
        ],
    )
    def test_the_tool_writes_nothing_to_stdout(
        self, tool, module_name, tmp_path, monkeypatch, capfd
    ):
        module = tmp_path / f"{module_name}.py"
        module.write_text(_NOISY_DOMAIN, encoding="utf-8")
        monkeypatch.syspath_prepend(str(tmp_path))

        assert tool(f"{module}:domain")

        captured = capfd.readouterr()
        assert captured.out == ""
        assert "LOADING" in captured.err

    def test_introspect_sends_a_lint_rule_output_to_stderr(
        self, tmp_path, monkeypatch, capfd
    ):
        module_name = "noisy_mcp_lint_2103"
        rule_name = "noisy_mcp_lint_rule_2103"
        domain_dir = tmp_path / "domain"
        domain_dir.mkdir()
        module = domain_dir / f"{module_name}.py"
        module.write_text(_NOISY_DOMAIN, encoding="utf-8")
        (domain_dir / "domain.toml").write_text(
            f'[lint]\nrules = ["{rule_name}.check_names"]\n', encoding="utf-8"
        )
        # The rule sits outside the domain directory, so only the IR build
        # imports it.
        rules = tmp_path / "rules"
        rules.mkdir()
        (rules / f"{rule_name}.py").write_text(_LINT_RULE, encoding="utf-8")
        monkeypatch.syspath_prepend(str(rules))
        monkeypatch.syspath_prepend(str(domain_dir))

        assert tools.introspect(f"{module}:domain")

        captured = capfd.readouterr()
        assert captured.out == ""
        assert "LINTRUN" in captured.err

    def test_an_atexit_print_goes_to_stderr(self, tmp_path, capfd):
        module = tmp_path / "mcp_atexit_2726.py"
        shutil.copyfile(DOMAINS / "atexit_domain.py", module)

        assert tools.check(f"{module}:domain")["domain"] == "McpAtexit"

        captured = capfd.readouterr()
        assert captured.out == ""
        assert "ATEXIT" in captured.err

    @pytest.mark.parametrize("tool", [tools.check, tools.validate, tools.introspect])
    def test_an_info_line_logged_at_import_goes_to_stderr(
        self, tool, tmp_path, monkeypatch, capfd
    ):
        # The ``test`` environment resolves to WARNING, which would hide the line.
        monkeypatch.setenv("PROTEAN_ENV", "development")
        monkeypatch.delenv("PROTEAN_LOG_LEVEL", raising=False)
        module = tmp_path / "mcp_info_2859.py"
        shutil.copyfile(DOMAINS / "logging_domain.py", module)

        assert tool(f"{module}:domain")

        captured = capfd.readouterr()
        assert captured.out == ""
        assert "STDLIB_INFO_2859" in captured.err


def _aggregate_names(ir: dict) -> set[str]:
    names = {cluster["aggregate"]["name"] for cluster in ir["clusters"].values()}
    assert names
    return names


@pytest.mark.no_test_domain
class TestReadToolsSeeEdits:
    """Each call loads the domain in a new process, so it reads the files as they are now."""

    def test_introspect_shows_an_aggregate_added_after_the_first_call(self, tmp_path):
        module = tmp_path / "mcp_edit_single_2726.py"
        shutil.copyfile(DOMAINS / "edited_account.py", module)

        before = _aggregate_names(tools.introspect(f"{module}:domain"))
        shutil.copyfile(DOMAINS / "edited_account_customer.py", module)
        after = _aggregate_names(tools.introspect(f"{module}:domain"))

        assert before == {"Account"}
        assert after == {"Account", "Customer"}

    def test_introspect_shows_an_edit_to_a_second_module_of_the_package(self, tmp_path):
        package = tmp_path / "mcp_edit_pkg_2726"
        package.mkdir()
        (package / "__init__.py").write_text("", encoding="utf-8")
        shutil.copyfile(DOMAINS / "edited_package_domain.py", package / "domain.py")
        models = package / "models.py"
        shutil.copyfile(DOMAINS / "edited_package_models.py", models)
        path = f"{package / 'domain.py'}:domain"

        before = _aggregate_names(tools.introspect(path))
        shutil.copyfile(DOMAINS / "edited_package_models_customer.py", models)
        after = _aggregate_names(tools.introspect(path))

        assert before == {"Account"}
        assert after == {"Account", "Customer"}

    @pytest.mark.parametrize(
        ("tool", "module_name"),
        [
            (tools.validate, "mcp_edit_break_validate_2726"),
            (tools.check, "mcp_edit_break_check_2726"),
            (tools.introspect, "mcp_edit_break_introspect_2726"),
        ],
    )
    def test_a_file_broken_after_a_good_call_reports_the_syntax_error(
        self, tool, module_name, tmp_path
    ):
        module = tmp_path / f"{module_name}.py"
        shutil.copyfile(DOMAINS / "edited_account.py", module)
        assert tool(f"{module}:domain")

        module.write_text("this is not python(\n", encoding="utf-8")

        with pytest.raises(
            tools.McpToolError,
            match=r"Error loading Protean domain: .*was never closed",
        ):
            tool(f"{module}:domain")

    def test_the_calling_process_never_imports_the_domain(self, tmp_path):
        module_name = "mcp_edit_parent_clean_2726"
        module = tmp_path / f"{module_name}.py"
        shutil.copyfile(DOMAINS / "edited_account.py", module)

        assert tools.check(f"{module}:domain")["domain"] == "Edited"
        assert not [name for name in sys.modules if module_name in name]

    def test_a_domain_that_calls_sys_exit_raises_a_tool_error(self, tmp_path):
        module = tmp_path / "mcp_sys_exit_2726.py"
        shutil.copyfile(DOMAINS / "sys_exit_domain.py", module)

        with pytest.raises(tools.McpToolError, match=r"the code called sys\.exit\(3\)"):
            tools.check(f"{module}:domain")

    def test_a_domain_that_kills_its_process_raises_a_tool_error(self, tmp_path):
        module = tmp_path / "mcp_os_exit_2726.py"
        shutil.copyfile(DOMAINS / "os_exit_domain.py", module)

        with pytest.raises(
            tools.McpToolError, match="ended before it returned a result"
        ):
            tools.introspect(f"{module}:domain")

    def test_an_edit_that_keeps_the_size_and_mtime_is_seen(self, tmp_path):
        # CPython takes a ``.pyc`` as fresh when the source's size and
        # whole-second mtime match. The edit keeps both, so only a load that
        # skips the project's bytecode cache sees ``Invoice``.
        module = tmp_path / "mcp_same_size_2726.py"
        shutil.copyfile(DOMAINS / "edited_account.py", module)
        py_compile.compile(str(module), doraise=True)
        written = module.stat()

        shutil.copyfile(DOMAINS / "edited_invoice_same_size.py", module)
        os.utime(module, ns=(written.st_atime_ns, written.st_mtime_ns))
        assert module.stat().st_size == written.st_size

        assert _aggregate_names(tools.introspect(f"{module}:domain")) == {"Invoice"}

    def test_a_same_size_edit_to_a_traversed_module_is_seen(self, tmp_path):
        # ``domain.py`` does not import ``models.py``, so only domain traversal
        # loads it, through ``importlib.util.spec_from_file_location``.
        package = tmp_path / "mcp_traversed_2726"
        package.mkdir()
        (package / "__init__.py").write_text("", encoding="utf-8")
        shutil.copyfile(DOMAINS / "traversed_domain.py", package / "domain.py")
        models = package / "models.py"
        shutil.copyfile(DOMAINS / "traversed_account.py", models)
        py_compile.compile(str(models), doraise=True)
        written = models.stat()

        shutil.copyfile(DOMAINS / "traversed_invoice_same_size.py", models)
        os.utime(models, ns=(written.st_atime_ns, written.st_mtime_ns))
        assert models.stat().st_size == written.st_size

        path = f"{package / 'domain.py'}:domain"
        assert _aggregate_names(tools.introspect(path)) == {"Invoice"}

    def test_a_broken_second_module_of_the_package_is_reported(self, tmp_path):
        package = tmp_path / "mcp_edit_pkg_broken_2726"
        package.mkdir()
        (package / "__init__.py").write_text("", encoding="utf-8")
        shutil.copyfile(DOMAINS / "edited_package_domain.py", package / "domain.py")
        models = package / "models.py"
        shutil.copyfile(DOMAINS / "edited_package_models.py", models)
        path = f"{package / 'domain.py'}:domain"
        assert tools.validate(path)["valid"] is True

        models.write_text("this is not python(\n", encoding="utf-8")

        with pytest.raises(tools.McpToolError, match="was never closed"):
            tools.validate(path)

    def test_an_import_error_in_a_second_module_is_reported(self, tmp_path):
        package = tmp_path / "mcp_edit_pkg_import_2726"
        package.mkdir()
        (package / "__init__.py").write_text("", encoding="utf-8")
        shutil.copyfile(DOMAINS / "edited_package_domain.py", package / "domain.py")
        shutil.copyfile(
            DOMAINS / "edited_package_models_import_error.py", package / "models.py"
        )

        with pytest.raises(tools.McpToolError, match="mcp_no_such_module_2726"):
            tools.validate(f"{package / 'domain.py'}:domain")

    def test_a_domain_that_leaves_a_thread_running_still_returns(self, tmp_path):
        # The domain starts a non-daemon thread that sleeps for 60 seconds, so
        # its process cannot exit on its own. The tool returns the result and
        # ends the process.
        module = tmp_path / "mcp_thread_2726.py"
        shutil.copyfile(DOMAINS / "thread_domain.py", module)

        started = time.monotonic()
        report = tools.check(f"{module}:domain")

        assert report["domain"] == "McpThread"
        assert time.monotonic() - started < 30

    def test_the_guide_no_longer_asks_for_a_server_restart(self):
        guide = Path("docs/guides/giving-agents-domain-context.md").read_text(
            encoding="utf-8"
        )
        assert "new process" in guide
        assert "restart" not in guide.lower()


def _edit_behind_the_cache(module: Path, new_source: bytes) -> None:
    """Compile *module*, then replace its source and keep its size and mtime."""
    # A timestamp ``.pyc`` stays valid after the edit. The default mode becomes a
    # hash check when ``SOURCE_DATE_EPOCH`` is set.
    py_compile.compile(
        str(module),
        doraise=True,
        invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP,
    )
    written = module.stat()
    module.write_bytes(new_source)
    os.utime(module, ns=(written.st_atime_ns, written.st_mtime_ns))
    assert module.stat().st_size == written.st_size
    assert module.stat().st_mtime_ns == written.st_mtime_ns


def _write_domain_with_limit(module: Path, limit_import: str) -> None:
    """Write the library fixture domain with *limit_import* as its limit's source."""
    source = (DOMAINS / "imports_installed_library.py").read_text(encoding="utf-8")
    library_import = "from mcp_installed_library_2860.limits import NAME_LENGTH"
    assert library_import in source
    module.write_text(source.replace(library_import, limit_import), encoding="utf-8")


def _name_max_length(ir: dict) -> int:
    (cluster,) = ir["clusters"].values()
    return cluster["aggregate"]["fields"]["name"]["max_length"]


@pytest.fixture
def install_package(request):
    """Return a function that creates a package in ``site-packages``.

    Each package has its own finalizer, so one failed removal leaves no other
    package behind.
    """

    def install(name: str, domain_source: str | None = None) -> Path:
        package = Path(sysconfig.get_paths()["purelib"]) / name
        package.mkdir()
        request.addfinalizer(lambda: shutil.rmtree(package))
        (package / "__init__.py").write_text("", encoding="utf-8")
        if domain_source is not None:
            shutil.copyfile(DOMAINS / domain_source, package / "domain.py")
        return package

    return install


@pytest.fixture
def split_package(install_package, monkeypatch):
    """Return a function that installs a package whose ``__init__.py`` adds a folder.

    *init_head* and *init_tail* are the code before and after the line that adds the
    folder. The function returns the package's first folder and the added second
    folder.
    """

    def install(
        name: str, extend: str = "by hand", init_head: str = "", init_tail: str = ""
    ) -> tuple[Path, Path]:
        first = install_package(name)
        container = install_package(f"{name}_second")
        (container / "__init__.py").unlink()
        second = container / name
        second.mkdir()
        if extend == "extend_path":
            # The child process gets a copy of this ``sys.path``.
            monkeypatch.setattr(sys, "path", [*sys.path, str(container)])
            init = (
                "from pkgutil import extend_path\n"
                "__path__ = extend_path(__path__, __name__)\n"
            )
        else:
            init = f"__path__.append({str(second)!r})\n"
        (first / "__init__.py").write_text(
            init_head + init + init_tail, encoding="utf-8"
        )
        return first, second

    return install


@pytest.fixture
def limit_beside_loaded_package(tmp_path, monkeypatch):
    """Return a function that loads ``limits.py`` while a given package is loaded.

    The file lies in ``site-packages/added`` of the test's folder. The function
    returns 90 when it compiles from source and 50 when it loads from the cache.
    """
    libraries = tmp_path.resolve() / "site-packages"
    limits = libraries / "added" / "limits.py"
    limits.parent.mkdir(parents=True)
    limits.write_bytes(b"NAME_LENGTH = 50\n")
    _edit_behind_the_cache(limits, b"NAME_LENGTH = 90\n")

    def load(package: object, before_load: Callable[[], None] | None = None) -> int:
        loader_class = importlib.machinery.SourceFileLoader
        monkeypatch.setattr(sys, "path", [*sys.path])
        monkeypatch.setattr(tools, "_cached_roots", lambda: [libraries])
        # This call restores the loader's own ``get_code`` when the test ends.
        monkeypatch.setattr(loader_class, "get_code", loader_class.get_code)
        tools._import_sources_without_bytecode_cache("mcp_loaded_3150.domain:domain")
        if before_load is not None:
            before_load()
        # The package loads after the patch, as it does in the child process. It
        # leaves ``sys.modules`` before the test ends, because the suite's teardown
        # raises for a ``__path__`` that is not iterable or has a non-string entry.
        with monkeypatch.context() as patch:
            patch.setitem(sys.modules, "mcp_loaded_3150", package)
            code = loader_class("limits", str(limits)).get_code("limits")
        namespace: dict[str, int] = {}
        exec(code, namespace)
        return namespace["NAME_LENGTH"]

    return load


@pytest.mark.no_test_domain
class TestReadToolsSeeEditsToAnInstalledDomain:
    """The selected domain's package compiles from source inside ``site-packages``."""

    @pytest.fixture(autouse=True)
    def no_protean_domain(self, monkeypatch):
        monkeypatch.delenv("PROTEAN_DOMAIN", raising=False)

    def test_an_edit_is_seen_through_the_file_path(self, install_package):
        package = install_package("mcp_installed_path_2860", "edited_account.py")
        module = package / "domain.py"
        _edit_behind_the_cache(
            module, (DOMAINS / "edited_invoice_same_size.py").read_bytes()
        )

        assert _aggregate_names(tools.introspect(f"{module}:domain")) == {"Invoice"}

    def test_an_edit_is_seen_through_the_module_string(self, install_package):
        package = install_package("mcp_installed_string_2860", "edited_account.py")
        _edit_behind_the_cache(
            package / "domain.py",
            (DOMAINS / "edited_invoice_same_size.py").read_bytes(),
        )

        ir = tools.introspect("mcp_installed_string_2860.domain:domain")

        assert _aggregate_names(ir) == {"Invoice"}

    def test_an_edit_to_a_traversed_module_is_seen(self, install_package):
        package = install_package("mcp_installed_traversed_2860", "traversed_domain.py")
        models = package / "models.py"
        shutil.copyfile(DOMAINS / "traversed_account.py", models)
        _edit_behind_the_cache(
            models, (DOMAINS / "traversed_invoice_same_size.py").read_bytes()
        )

        ir = tools.introspect(f"{package / 'domain.py'}:domain")

        assert _aggregate_names(ir) == {"Invoice"}

    def test_an_edit_to_a_parent_init_is_seen(self, install_package):
        package = install_package("mcp_installed_init_2860")
        init = package / "__init__.py"
        init.write_bytes(b"NAME_LENGTH = 50\n")
        _edit_behind_the_cache(init, b"NAME_LENGTH = 90\n")
        sales = package / "sales"
        sales.mkdir()
        (sales / "__init__.py").write_bytes(b"")
        _write_domain_with_limit(sales / "domain.py", "from .. import NAME_LENGTH")

        ir = tools.introspect("mcp_installed_init_2860.sales.domain:domain")

        assert _name_max_length(ir) == 90

    @pytest.mark.parametrize("form", ["path", "module string"])
    def test_an_edit_is_seen_in_a_folder_without_an_init(self, install_package, form):
        name = f"mcp_installed_flat_{form.replace(' ', '_')}_2860"
        package = install_package(name, "traversed_domain.py")
        (package / "__init__.py").unlink()
        models = package / "models.py"
        shutil.copyfile(DOMAINS / "traversed_account.py", models)
        _edit_behind_the_cache(
            models, (DOMAINS / "traversed_invoice_same_size.py").read_bytes()
        )
        domain_path = package / "domain.py" if form == "path" else f"{name}.domain"

        ir = tools.introspect(f"{domain_path}:domain")

        assert _aggregate_names(ir) == {"Invoice"}

    @pytest.mark.parametrize("form", ["path", "module string"])
    def test_an_edit_to_a_namespace_sibling_is_seen(self, install_package, form):
        name = f"mcp_installed_ns_{form.replace(' ', '_')}_2860"
        namespace = install_package(name)
        (namespace / "__init__.py").unlink()
        for folder in ("common", "sales"):
            (namespace / folder).mkdir()
            (namespace / folder / "__init__.py").write_bytes(b"")
        limits = namespace / "common" / "limits.py"
        limits.write_bytes(b"NAME_LENGTH = 50\n")
        _edit_behind_the_cache(limits, b"NAME_LENGTH = 90\n")
        module = namespace / "sales" / "domain.py"
        _write_domain_with_limit(
            module, f"from {name}.common.limits import NAME_LENGTH"
        )
        domain_path = module if form == "path" else f"{name}.sales.domain"

        ir = tools.introspect(f"{domain_path}:domain")

        assert _name_max_length(ir) == 90

    def test_an_edit_to_a_top_level_module_is_seen(self, request):
        module = Path(sysconfig.get_paths()["purelib"]) / "mcp_installed_file_2860.py"
        assert not module.exists()
        cached = Path(importlib.util.cache_from_source(str(module)))
        request.addfinalizer(lambda: cached.unlink(missing_ok=True))
        request.addfinalizer(lambda: module.unlink(missing_ok=True))
        # Traversal of the module's own folder would import all of
        # ``site-packages``, so the root path names no folder. A domain without a
        # folder holds only the elements that its decorators register.
        account = (DOMAINS / "top_level_account.py").read_bytes()
        module.write_bytes(account)
        _edit_behind_the_cache(module, account.replace(b"Account", b"Invoice"))

        ir = tools.introspect("mcp_installed_file_2860:domain")

        assert _aggregate_names(ir) == {"Invoice"}

    def test_an_exit_in_an_import_finder_is_reported(self, tmp_path, monkeypatch):
        # The child runs ``sitecustomize`` at startup, before the domain lookup.
        shutil.copyfile(
            DOMAINS / "exiting_import_finder.py", tmp_path / "sitecustomize.py"
        )
        monkeypatch.setenv("PYTHONPATH", str(tmp_path))

        with pytest.raises(tools.McpToolError, match=r"the code called sys\.exit\(7\)"):
            tools.introspect("mcp_exits_2860.domain:domain")

    def test_another_installed_package_keeps_its_bytecode_cache(self, install_package):
        library = install_package("mcp_installed_library_2860")
        limits = library / "limits.py"
        limits.write_bytes(b"NAME_LENGTH = 50\n")
        _edit_behind_the_cache(limits, b"NAME_LENGTH = 90\n")
        package = install_package(
            "mcp_installed_consumer_2860", "imports_installed_library.py"
        )

        ir = tools.introspect(f"{package / 'domain.py'}:domain")

        assert _name_max_length(ir) == 50

    @pytest.mark.parametrize("form", ["path", "module string"])
    def test_a_sibling_in_a_nested_search_folder_keeps_its_bytecode_cache(
        self, install_package, monkeypatch, form
    ):
        suffix = f"{form.replace(' ', '_')}_2860"
        bundle = install_package(f"mcp_installed_bundle_{suffix}")
        (bundle / "__init__.py").unlink()
        library = bundle / f"mcp_bundled_library_{suffix}"
        package = bundle / f"mcp_bundled_domain_{suffix}"
        for folder in (library, package):
            folder.mkdir()
            (folder / "__init__.py").write_bytes(b"")
        limits = library / "limits.py"
        limits.write_bytes(b"NAME_LENGTH = 50\n")
        _edit_behind_the_cache(limits, b"NAME_LENGTH = 90\n")
        module = package / "domain.py"
        _write_domain_with_limit(
            module, f"from {library.name}.limits import NAME_LENGTH"
        )
        account = module.read_bytes()
        _edit_behind_the_cache(module, account.replace(b"Account", b"Invoice"))
        # The child process gets a copy of this ``sys.path``.
        monkeypatch.setattr(sys, "path", [*sys.path, str(bundle)])
        domain_path = module if form == "path" else f"{package.name}.domain"

        ir = tools.introspect(f"{domain_path}:domain")

        assert _aggregate_names(ir) == {"Invoice"}
        assert _name_max_length(ir) == 50

    def test_an_edit_beside_a_top_level_module_in_a_search_folder_is_seen(
        self, install_package, monkeypatch
    ):
        folder = install_package("mcp_installed_search_2860", "traversed_domain.py")
        (folder / "__init__.py").unlink()
        models = folder / "models.py"
        shutil.copyfile(DOMAINS / "traversed_account.py", models)
        _edit_behind_the_cache(
            models, (DOMAINS / "traversed_invoice_same_size.py").read_bytes()
        )
        monkeypatch.setattr(sys, "path", [*sys.path, str(folder)])

        ir = tools.introspect(f"{folder / 'domain.py'}:domain")

        assert _aggregate_names(ir) == {"Invoice"}

    def test_an_edit_is_seen_in_a_loaded_package_without_a_spec(
        self, install_package, tmp_path, monkeypatch
    ):
        package = install_package("mcp_installed_no_spec_2860", "edited_account.py")
        (package / "__init__.py").unlink()
        _edit_behind_the_cache(
            package / "domain.py",
            (DOMAINS / "edited_invoice_same_size.py").read_bytes(),
        )
        # The child runs ``sitecustomize`` at startup, as it runs a ``.pth`` file.
        shutil.copyfile(
            DOMAINS / "loads_namespace_without_spec.py", tmp_path / "sitecustomize.py"
        )
        monkeypatch.setenv("PYTHONPATH", str(tmp_path))

        ir = tools.introspect("mcp_installed_no_spec_2860.domain:domain")

        assert _aggregate_names(ir) == {"Invoice"}

    def test_protean_domain_selects_the_package_that_compiles_from_source(
        self, install_package, monkeypatch
    ):
        package = install_package("mcp_installed_env_2860", "edited_account.py")
        _edit_behind_the_cache(
            package / "domain.py",
            (DOMAINS / "edited_invoice_same_size.py").read_bytes(),
        )
        monkeypatch.setenv("PROTEAN_DOMAIN", "mcp_installed_env_2860.domain:domain")

        assert _aggregate_names(tools.introspect(CLEAN_DOMAIN)) == {"Invoice"}

    def test_a_missing_installed_module_raises_a_clean_error(self):
        with pytest.raises(tools.McpToolError, match="Could not import"):
            tools.introspect("mcp_not_installed_2860.domain:domain")

    def test_libraries_inside_the_project_folder_keep_their_bytecode_cache(
        self, tmp_path, monkeypatch
    ):
        # The project is a package that contains the virtual environment, and it
        # lies outside every cached root.
        project = tmp_path / "mcp_project_with_venv_2860"
        libraries = project / ".venv" / "site-packages"
        libraries.mkdir(parents=True)
        (project / "__init__.py").write_text("", encoding="utf-8")
        shutil.copyfile(DOMAINS / "edited_account.py", project / "domain.py")
        limits = libraries / "limits.py"
        limits.write_bytes(b"NAME_LENGTH = 50\n")
        _edit_behind_the_cache(limits, b"NAME_LENGTH = 90\n")

        loader_class = importlib.machinery.SourceFileLoader
        monkeypatch.setattr(sys, "path", [*sys.path])
        monkeypatch.setattr(tools, "_cached_roots", lambda: [libraries.resolve()])
        # This call restores the loader's own ``get_code`` when the test ends.
        monkeypatch.setattr(loader_class, "get_code", loader_class.get_code)
        tools._import_sources_without_bytecode_cache(f"{project / 'domain.py'}:domain")

        code = loader_class("limits", str(limits)).get_code("limits")
        assert 50 in code.co_consts
        assert 90 not in code.co_consts

    @pytest.mark.parametrize("extend", ["extend_path", "by hand"])
    def test_an_edit_in_a_folder_the_package_adds_is_seen(self, split_package, extend):
        name = f"mcp_split_{extend.replace(' ', '_')}_3150"
        _, second = split_package(name, extend)
        module = second / "domain.py"
        shutil.copyfile(DOMAINS / "edited_account.py", module)
        _edit_behind_the_cache(
            module, (DOMAINS / "edited_invoice_same_size.py").read_bytes()
        )

        ir = tools.introspect(f"{name}.domain:domain")

        assert _aggregate_names(ir) == {"Invoice"}

    def test_an_edit_is_seen_when_the_init_of_a_split_package_imports_the_domain(
        self, split_package
    ):
        name = "mcp_split_eager_3150"
        _, second = split_package(name, init_tail="from .domain import domain\n")
        module = second / "domain.py"
        shutil.copyfile(DOMAINS / "edited_account.py", module)
        _edit_behind_the_cache(
            module, (DOMAINS / "edited_invoice_same_size.py").read_bytes()
        )

        ir = tools.introspect(f"{name}.domain:domain")

        assert _aggregate_names(ir) == {"Invoice"}

    def test_an_edit_is_seen_when_a_split_package_first_imports_a_library(
        self, install_package, split_package
    ):
        # The library loads before the package adds its second folder.
        library = install_package("mcp_split_early_library_3150")
        name = "mcp_split_late_3150"
        _, second = split_package(name, init_head=f"import {library.name}\n")
        module = second / "domain.py"
        shutil.copyfile(DOMAINS / "edited_account.py", module)
        _edit_behind_the_cache(
            module, (DOMAINS / "edited_invoice_same_size.py").read_bytes()
        )

        ir = tools.introspect(f"{name}.domain:domain")

        assert _aggregate_names(ir) == {"Invoice"}

    def test_an_edit_is_seen_when_a_split_package_replaces_its_module(
        self, split_package
    ):
        name = "mcp_split_wrapped_3150"
        wrapper = (
            "import sys\n"
            "class Wrapper:\n"
            "    def __init__(self, module):\n"
            "        self.module = module\n"
            "    def __getattr__(self, name):\n"
            "        return getattr(self.module, name)\n"
            "sys.modules[__name__] = Wrapper(sys.modules[__name__])\n"
        )
        _, second = split_package(name, init_tail=wrapper)
        module = second / "domain.py"
        shutil.copyfile(DOMAINS / "edited_account.py", module)
        _edit_behind_the_cache(
            module, (DOMAINS / "edited_invoice_same_size.py").read_bytes()
        )

        ir = tools.introspect(f"{name}.domain:domain")

        assert _aggregate_names(ir) == {"Invoice"}

    def test_an_edit_in_an_added_folder_is_seen_through_a_file_path(
        self, split_package
    ):
        first, second = split_package("mcp_split_file_path_3150")
        limits = second / "limits.py"
        limits.write_bytes(b"NAME_LENGTH = 50\n")
        _edit_behind_the_cache(limits, b"NAME_LENGTH = 90\n")
        _write_domain_with_limit(first / "domain.py", "from .limits import NAME_LENGTH")

        ir = tools.introspect(f"{first / 'domain.py'}:domain")

        assert _name_max_length(ir) == 90

    def test_an_edit_to_a_traversed_module_of_a_split_package_is_seen(
        self, split_package
    ):
        name = "mcp_split_traversed_3150"
        _, second = split_package(name)
        shutil.copyfile(DOMAINS / "traversed_domain.py", second / "domain.py")
        models = second / "models.py"
        shutil.copyfile(DOMAINS / "traversed_account.py", models)
        _edit_behind_the_cache(
            models, (DOMAINS / "traversed_invoice_same_size.py").read_bytes()
        )

        ir = tools.introspect(f"{name}.domain:domain")

        assert _aggregate_names(ir) == {"Invoice"}

    @pytest.mark.parametrize("extend", ["extend_path", "by hand"])
    def test_an_edit_to_the_init_of_a_split_package_is_seen(
        self, split_package, extend
    ):
        name = f"mcp_split_init_{extend.replace(' ', '_')}_3150"
        first, second = split_package(name, extend, init_tail="NAME_LENGTH = 50\n")
        init = first / "__init__.py"
        _edit_behind_the_cache(
            init, init.read_bytes().replace(b"NAME_LENGTH = 50", b"NAME_LENGTH = 90")
        )
        _write_domain_with_limit(second / "domain.py", "from . import NAME_LENGTH")

        ir = tools.introspect(f"{name}.domain:domain")

        assert _name_max_length(ir) == 90

    def test_another_package_keeps_its_bytecode_cache_beside_a_split_package(
        self, install_package, split_package
    ):
        library = install_package("mcp_split_library_3150")
        limits = library / "limits.py"
        limits.write_bytes(b"NAME_LENGTH = 50\n")
        _edit_behind_the_cache(limits, b"NAME_LENGTH = 90\n")
        name = "mcp_split_consumer_3150"
        _, second = split_package(name)
        module = second / "domain.py"
        _write_domain_with_limit(
            module, f"from {library.name}.limits import NAME_LENGTH"
        )
        account = module.read_bytes()
        _edit_behind_the_cache(module, account.replace(b"Account", b"Invoice"))

        ir = tools.introspect(f"{name}.domain:domain")

        assert _aggregate_names(ir) == {"Invoice"}
        assert _name_max_length(ir) == 50

    @pytest.mark.parametrize(
        ("package_path", "expected"),
        [
            (["{libraries}/added"], 90),
            ([5, "null\0character", "{libraries}/loop", "{libraries}/added"], 90),
            (["{libraries}"], 50),
            (["{libraries}/.."], 50),
            (5, 50),
            (None, 50),
        ],
        ids=[
            "added folder",
            "unusable entries before the added folder",
            "cached root",
            "parent of a cached root",
            "not iterable",
            "none",
        ],
    )
    def test_the_path_of_the_loaded_package_selects_what_compiles_from_source(
        self, tmp_path, limit_beside_loaded_package, package_path, expected
    ):
        libraries = tmp_path.resolve() / "site-packages"
        (libraries / "loop").symlink_to(libraries / "loop")
        if isinstance(package_path, list):
            package_path = [
                entry.replace("{libraries}", str(libraries))
                if isinstance(entry, str)
                else entry
                for entry in package_path
            ]
        package = ModuleType("mcp_loaded_3150")
        package.__path__ = package_path

        assert limit_beside_loaded_package(package) == expected

    def test_a_relative_path_entry_is_skipped_when_the_current_folder_is_deleted(
        self, tmp_path, monkeypatch, limit_beside_loaded_package
    ):
        deleted = tmp_path / "deleted"
        deleted.mkdir()
        package = ModuleType("mcp_loaded_3150")
        added = tmp_path.resolve() / "site-packages" / "added"
        package.__path__ = ["relative", str(added)]

        # The suite's teardown reads the current folder, so the test leaves the
        # deleted one first.
        with monkeypatch.context() as patch:
            patch.chdir(deleted)
            limit = limit_beside_loaded_package(package, before_load=deleted.rmdir)

        assert limit == 90

    def test_a_path_that_the_class_of_a_module_computes_is_read(
        self, tmp_path, limit_beside_loaded_package
    ):
        class ComputedPath(ModuleType):
            @property
            def __path__(self):
                return [str(tmp_path / "site-packages" / "added")]

        assert limit_beside_loaded_package(ComputedPath("mcp_loaded_3150")) == 90

    def test_a_path_that_raises_when_it_is_read_keeps_the_bytecode_cache(
        self, limit_beside_loaded_package
    ):
        class BrokenPath(ModuleType):
            @property
            def __path__(self):
                raise RuntimeError("no path")

        assert limit_beside_loaded_package(BrokenPath("mcp_loaded_3150")) == 50

    def test_the_getattr_function_of_a_plain_module_never_runs(
        self, limit_beside_loaded_package
    ):
        requested = []

        def module_getattr(name):
            requested.append(name)
            raise AttributeError(name)

        module = ModuleType("mcp_loaded_3150")
        module.__getattr__ = module_getattr

        assert limit_beside_loaded_package(module) == 50
        assert requested == []

    def test_an_iterator_path_keeps_its_entries(
        self, tmp_path, limit_beside_loaded_package
    ):
        added = str(tmp_path / "site-packages" / "added")
        package = ModuleType("mcp_loaded_3150")
        package.__path__ = iter([added])

        assert limit_beside_loaded_package(package) == 50
        assert list(package.__path__) == [added]

    def test_the_source_root_is_inside_the_innermost_cached_root(
        self, tmp_path, monkeypatch
    ):
        # A stray ``__init__.py`` makes the package root the libraries folder.
        libraries = tmp_path.resolve() / "stdlib" / "site-packages"
        package = libraries / "acme_2860"
        package.mkdir(parents=True)
        (libraries / "__init__.py").write_bytes(b"")
        (package / "__init__.py").write_bytes(b"")
        (package / "domain.py").write_bytes(b"")
        monkeypatch.setattr(sys, "path", [*sys.path])
        cached_roots = [libraries.parent, libraries]

        roots = tools._source_roots(f"{package / 'domain.py'}:domain", cached_roots)
        assert roots == [package]

        roots = tools._source_roots(str(libraries), cached_roots)
        assert roots == []


@pytest.mark.no_test_domain
class TestChildErrorsReachTheCaller:
    """An error the domain process raises reaches the public tool with its prefix."""

    def test_check_reports_an_unresolved_association(self, tmp_path):
        module = tmp_path / "mcp_unresolved_check_2726.py"
        shutil.copyfile(DOMAINS / "unresolved_domain.py", module)

        with pytest.raises(
            tools.McpToolError, match="Error checking Protean domain: .*NoSuchEntity"
        ):
            tools.check(f"{module}:domain")

    def test_introspect_reports_an_unresolved_association(self, tmp_path):
        module = tmp_path / "mcp_unresolved_introspect_2726.py"
        shutil.copyfile(DOMAINS / "unresolved_domain.py", module)

        with pytest.raises(
            tools.McpToolError,
            match="Error initialising Protean domain: .*NoSuchEntity",
        ):
            tools.introspect(f"{module}:domain")

    def _domain_with_lint_rule(self, tmp_path, monkeypatch, rule_file, rule_name):
        domain_dir = tmp_path / "domain"
        domain_dir.mkdir()
        module = domain_dir / f"{rule_name}_domain.py"
        shutil.copyfile(DOMAINS / "edited_account.py", module)
        (domain_dir / "domain.toml").write_text(
            f'[lint]\nrules = ["{rule_name}.check_names"]\n', encoding="utf-8"
        )
        rules = tmp_path / "rules"
        rules.mkdir()
        shutil.copyfile(DOMAINS / rule_file, rules / f"{rule_name}.py")
        # The parent can import the rule too, so unpickling an object of the
        # rule's class would import the rule module here.
        monkeypatch.syspath_prepend(str(rules))
        monkeypatch.syspath_prepend(str(domain_dir))
        return f"{module}:domain"

    def test_a_lint_rule_value_of_its_own_class_arrives_as_plain_data(
        self, tmp_path, monkeypatch
    ):
        rule_name = "mcp_enum_rule_2726"
        path = self._domain_with_lint_rule(
            tmp_path, monkeypatch, "lint_rule_enum_code.py", rule_name
        )

        ir = tools.introspect(path)

        codes = [diagnostic["code"] for diagnostic in ir["diagnostics"]]
        assert "MCP_ENUM_NAMING" in codes
        assert all(type(code) is str for code in codes)
        assert rule_name not in sys.modules
