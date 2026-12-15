import json
import os
import shutil
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from protean.cli import app
from tests.shared import change_working_directory_to, close_support_domains

runner = CliRunner()

DOMAINS = Path(__file__).parent / "domains"


@pytest.fixture(autouse=True)
def close_test7_domains():
    """Close each domain under ``support/domains`` a test or a CLI call left open.

    The test7 classes take their domain from the folder, so an open domain
    keeps them, and the next test that loads test7 raises.
    """
    yield
    close_support_domains()


class TestIRShowJSON:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_json_is_default_format(self):
        change_working_directory_to("test7")
        result = runner.invoke(app, ["ir", "show", "-d", "publishing7.py"])
        assert result.exit_code == 0
        ir = json.loads(result.output)
        assert isinstance(ir, dict)
        for key in (
            "$schema",
            "ir_version",
            "checksum",
            "clusters",
            "domain",
            "elements",
        ):
            assert key in ir
        assert ir["domain"]["name"] == "TEST7"


class TestIRShowCanonical:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_canonical_omits_generated_at_and_keeps_content_keys(self):
        change_working_directory_to("test7")
        result = runner.invoke(
            app, ["ir", "show", "-d", "publishing7.py", "--canonical"]
        )
        assert result.exit_code == 0
        ir = json.loads(result.output)
        assert "generated_at" not in ir
        for key in ("$schema", "ir_version", "checksum", "elements", "domain"):
            assert key in ir, f"canonical output dropped {key!r}"

    def test_default_includes_generated_at(self):
        change_working_directory_to("test7")
        result = runner.invoke(app, ["ir", "show", "-d", "publishing7.py"])
        ir = json.loads(result.output)
        assert "generated_at" in ir

    def test_canonical_is_stable_across_runs(self):
        change_working_directory_to("test7")
        first = runner.invoke(
            app, ["ir", "show", "-d", "publishing7.py", "--canonical"]
        )
        second = runner.invoke(
            app, ["ir", "show", "-d", "publishing7.py", "--canonical"]
        )
        assert first.exit_code == 0
        assert second.exit_code == 0
        assert first.output == second.output

    def test_canonical_is_noop_with_summary_format(self):
        # The CLI reference documents --canonical as json-only.
        change_working_directory_to("test7")
        result = runner.invoke(
            app,
            ["ir", "show", "-d", "publishing7.py", "-f", "summary", "--canonical"],
        )
        assert result.exit_code == 0
        assert "Domain:" in result.output

    def test_canonical_matches_fix_hook_output(self, tmp_path):
        # A user can follow the hook's `ir show` hint or let `--fix` regenerate
        # the baseline. Both writers must produce the same `.protean/ir.json`
        # bytes, with keys in the same order.
        from protean.cli.hooks import _regenerate_ir

        change_working_directory_to("test7")
        show_result = runner.invoke(
            app, ["ir", "show", "-d", "publishing7.py", "--canonical"]
        )
        _regenerate_ir("publishing7.py", tmp_path / ".protean")
        hook_bytes = (tmp_path / ".protean" / "ir.json").read_text(encoding="utf-8")
        assert show_result.output == hook_bytes


class TestIRShowSummary:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_summary_lists_domain_version_checksum_and_counts(self):
        # `ir show` accepts 'summary' and `ir check` does not, so each command
        # checks --format against its own set of values.
        change_working_directory_to("test7")
        result = runner.invoke(
            app, ["ir", "show", "-d", "publishing7.py", "-f", "summary"]
        )
        assert result.exit_code == 0
        for label in ("Domain:", "IR Version:", "Checksum:", "Element Counts"):
            assert label in result.output


class TestIRFormatValidation:
    """`ir show` and `ir check` reject an unknown --format before they load the domain.

    The tests can name a domain that does not exist for this reason.
    """

    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_show_rejects_bogus_format(self):
        result = runner.invoke(
            app,
            ["ir", "show", "-d", "some_domain", "-f", "bogus"],
            env={"COLUMNS": "200"},
        )
        assert result.exit_code != 0
        assert "invalid --format" in result.output
        # The error message lists the formats `ir show` accepts.
        assert "summary" in result.output

    def test_check_rejects_bogus_format(self):
        result = runner.invoke(
            app,
            ["ir", "check", "-d", "some_domain", "-f", "bogus"],
            env={"COLUMNS": "200"},
        )
        assert result.exit_code != 0
        assert "invalid --format" in result.output


class TestIRShowUpcasters:
    """Upcasters register through the standard lifecycle, so they appear in the IR that `protean ir show` renders.

    The test asserts on the return value of ``load_domain_ir``. That function
    returns the data `ir show` prints. In a shared test process, test order
    changes the stdout that CliRunner captures from the in-process CLI. Other
    tests cover the `ir show` renderer, which is generic over the elements index.
    """

    # An absolute path with an explicit `:domain` works from any working
    # directory, which the other classes in this file change. It also skips
    # directory discovery.
    _UPCASTER_DOMAIN = (
        f"{Path(__file__).resolve().parents[1] / 'support' / 'domains' / 'test29' / 'domain29.py'}"
        ":domain"
    )

    def test_upcaster_in_ir_elements_index(self):
        from protean.cli._ir_utils import load_domain_ir

        ir = load_domain_ir(self._UPCASTER_DOMAIN)
        upcasters = ir["elements"].get("UPCASTER", [])
        assert len(upcasters) == 1
        assert any("UpcastOrderPlacedV1ToV2" in fqn for fqn in upcasters)


class TestIRShowErrors:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_invalid_domain_aborts(self):
        change_working_directory_to("test7")
        result = runner.invoke(app, ["ir", "show", "-d", "nonexistent_domain.py"])
        assert result.exit_code != 0


@pytest.mark.no_test_domain
class TestIRShowLoadErrorOnStderr:
    def test_import_error_leaves_stdout_empty(self, tmp_path, monkeypatch):
        (tmp_path / "ir_show_import_raises.py").write_text(
            'raise RuntimeError("boom")\n'
        )
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        result = runner.invoke(app, ["ir", "show", "-d", "ir_show_import_raises.py"])

        assert result.exit_code == 1, result.output
        assert result.stdout == ""
        assert "Error loading Protean domain: RuntimeError: boom" in " ".join(
            result.stderr.split()
        )


@pytest.mark.no_test_domain
class TestIRShowBadLintConfig:
    def test_error_message_keeps_the_lint_table_name(self, tmp_path, monkeypatch):
        (tmp_path / "domain.toml").write_text("[lint]\nrules = 5\n")
        shutil.copyfile(DOMAINS / "bad_lint_ir_domain.py", tmp_path / "bad_lint_ir.py")
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        result = runner.invoke(app, ["ir", "show", "-d", "bad_lint_ir.py:domain"])

        assert result.exit_code == 1, result.output
        assert result.stdout == ""
        assert result.stderr.startswith(
            "Error: Error generating IR from Protean domain: [lint].rules must be a list"
        ), result.stderr
