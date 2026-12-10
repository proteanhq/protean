"""Tests for CLI `protean ir show` command."""

import json
import os
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from protean.cli import app
from tests.shared import change_working_directory_to

runner = CliRunner()


class TestIRShowJSON:
    """Tests for `protean ir show --format json`."""

    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_json_is_default_format(self):
        change_working_directory_to("test7")
        # No --format flag: the output is the IR as a JSON object.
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
    """Tests for `protean ir show --canonical`."""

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
        """Negative control: without --canonical, the timestamp is present."""
        change_working_directory_to("test7")
        result = runner.invoke(app, ["ir", "show", "-d", "publishing7.py"])
        ir = json.loads(result.output)
        assert "generated_at" in ir

    def test_canonical_is_stable_across_runs(self):
        """Two canonical runs of an unchanged domain produce identical output."""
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
        """--canonical has no effect on summary output (documented behavior)."""
        change_working_directory_to("test7")
        result = runner.invoke(
            app,
            ["ir", "show", "-d", "publishing7.py", "-f", "summary", "--canonical"],
        )
        assert result.exit_code == 0
        assert "Domain:" in result.output

    def test_canonical_matches_fix_hook_output(self, tmp_path):
        """`ir show --canonical` and the --fix hook write byte-identical baselines.

        Guards against key-ordering drift between the two baseline writers: a
        user who follows the hook's `ir show` hint and one who lets `--fix`
        regenerate must get the same `.protean/ir.json` bytes.
        """
        from protean.cli.hooks import _regenerate_ir

        change_working_directory_to("test7")
        show_result = runner.invoke(
            app, ["ir", "show", "-d", "publishing7.py", "--canonical"]
        )
        _regenerate_ir("publishing7.py", tmp_path / ".protean")
        hook_bytes = (tmp_path / ".protean" / "ir.json").read_text(encoding="utf-8")
        assert show_result.output == hook_bytes


class TestIRShowSummary:
    """Tests for `protean ir show --format summary`."""

    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_summary_lists_domain_version_checksum_and_counts(self):
        # ir show accepts 'summary' although ir check does not, so each
        # command checks --format against its own valid set.
        change_working_directory_to("test7")
        result = runner.invoke(
            app, ["ir", "show", "-d", "publishing7.py", "-f", "summary"]
        )
        assert result.exit_code == 0
        for label in ("Domain:", "IR Version:", "Checksum:", "Element Counts"):
            assert label in result.output


class TestIRFormatValidation:
    """`ir show` and `ir check` reject an unknown --format, each against its
    own valid set, before doing any work."""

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
        # Lists the values ir show actually accepts.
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
    """Upcasters register through the standard lifecycle, so they appear in the
    IR that `protean ir show` renders.

    Asserts against ``load_domain_ir`` (exactly the data `ir show` prints)
    rather than the CliRunner-captured stdout: capturing a subprocess-free
    CLI's stdout is order-fragile in a shared test process, and the `ir show`
    renderer over the elements index is generic and already covered.
    """

    # Absolute path + explicit `:domain`: cwd-independent (this file's other
    # classes chdir) and skips directory-traversal discovery.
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
    """Tests for error handling in `protean ir show`."""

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
        (tmp_path / "bad_lint_ir.py").write_text(
            "from protean import Domain\n\ndomain = Domain(name='BadLintIR')\n"
        )
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        result = runner.invoke(app, ["ir", "show", "-d", "bad_lint_ir.py:domain"])

        assert result.exit_code == 1, result.output
        assert result.stdout == ""
        # Rich wraps the error to the terminal width; join the words back up.
        printed = " ".join(result.stderr.split())
        assert printed.startswith(
            "Error: Error generating IR from Protean domain: [lint].rules must be a list"
        ), printed
