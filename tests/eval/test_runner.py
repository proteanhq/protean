from __future__ import annotations

import dataclasses
import shutil
import subprocess
from pathlib import Path

import pytest

from protean.dx.pack import PACK_VERSION, iter_skills
from tests.eval import runner as runner_module
from tests.eval import tools as tools_module
from tests.eval.discovery import (
    STRIPPED_ENV_VARS,
    discover_domain_arg,
    discover_import_package,
    stripped_env,
)
from tests.eval.drivers import (
    LIVE_DRIVER_ENV_VAR,
    Conversation,
    LiveDriverError,
    ReplayDriver,
    resolve_live_driver,
)
from tests.eval.runner import (
    RunnerError,
    build_pack_prompt,
    record,
    replay,
    run,
)
from tests.eval.tools import (
    TOOL_SPECS,
    TOOLS,
    _summarize_verify,
    execute_tool_call,
    run_verify,
)
from tests.eval.transcript import (
    ToolCall,
    Transcript,
    Turn,
    list_transcripts,
    transcript_path,
    transcript_version,
    transcripts_dir,
)
from tests.eval.workspace import Workspace, WorkspaceError

pytestmark = pytest.mark.no_test_domain

DOMAINS = Path(__file__).parent / "domains"

# Verify passes on this single-file slice. Its one write path clears the
# command-handler warning.
GREEN_DOMAIN = (DOMAINS / "green_domain.py").read_text(encoding="utf-8")

# protean check gates on the missing-command-handler warning, so verify fails.
ANEMIC_DOMAIN = (DOMAINS / "anemic_domain.py").read_text(encoding="utf-8")


class TestWorkspace:
    def test_write_tracks_and_read_round_trips(self, tmp_path: Path) -> None:
        workspace = Workspace(tmp_path)
        relpath = workspace.write("pkg/domain.py", "x = 1\n")
        assert relpath == "pkg/domain.py"
        assert workspace.read("pkg/domain.py") == "x = 1\n"

    def test_read_missing_file_raises(self, tmp_path: Path) -> None:
        workspace = Workspace(tmp_path)
        with pytest.raises(WorkspaceError):
            workspace.read("missing.py")

    def test_read_binary_file_raises(self, tmp_path: Path) -> None:
        workspace = Workspace(tmp_path)
        (tmp_path / "blob.pyc").write_bytes(b"\x00\x01\xfe\xff")
        with pytest.raises(WorkspaceError):
            workspace.read("blob.pyc")

    def test_list_dir_marks_directories(self, tmp_path: Path) -> None:
        workspace = Workspace(tmp_path)
        workspace.write("src/pkg/domain.py", "")
        workspace.write("README.md", "")
        assert workspace.list_dir(".") == ["README.md", "src/"]
        assert workspace.list_dir("src") == ["pkg/"]

    def test_list_dir_on_a_file_raises(self, tmp_path: Path) -> None:
        workspace = Workspace(tmp_path)
        workspace.write("domain.py", "")
        with pytest.raises(WorkspaceError):
            workspace.list_dir("domain.py")

    def test_absolute_path_is_rejected(self, tmp_path: Path) -> None:
        workspace = Workspace(tmp_path)
        with pytest.raises(WorkspaceError):
            workspace.write("/etc/passwd", "boom")

    def test_a_backslash_is_a_separator_not_a_filename(self, tmp_path: Path) -> None:
        workspace = Workspace(tmp_path)
        # A transcript recorded on Windows then replays the same tree on POSIX.
        assert workspace.write("src\\pkg\\domain.py", "x = 1\n") == "src/pkg/domain.py"
        assert (tmp_path / "src" / "pkg" / "domain.py").read_text() == "x = 1\n"
        assert workspace.read("src/pkg/domain.py") == "x = 1\n"

    @pytest.mark.parametrize("rel", ["C:/pkg/domain.py", "C:pkg", "\\\\host\\share\\x"])
    def test_a_windows_drive_or_unc_path_is_rejected(
        self, rel: str, tmp_path: Path
    ) -> None:
        """POSIX ``Path`` reads ``C:/pkg`` as a directory named ``C:``."""
        workspace = Workspace(tmp_path)
        with pytest.raises(WorkspaceError, match="relative to the workspace"):
            workspace.write(rel, "boom")

    def test_traversal_escape_is_rejected(self, tmp_path: Path) -> None:
        workspace = Workspace(tmp_path)
        with pytest.raises(WorkspaceError):
            workspace.write("../escape.py", "boom")

    def test_writing_to_the_root_is_rejected(self, tmp_path: Path) -> None:
        workspace = Workspace(tmp_path)
        with pytest.raises(WorkspaceError):
            workspace.write(".", "boom")

    def test_missing_root_is_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(WorkspaceError):
            Workspace(tmp_path / "does-not-exist")

    def test_project_hash_is_stable_across_workspaces(self, tmp_path: Path) -> None:
        (tmp_path / "a").mkdir()
        (tmp_path / "b").mkdir()
        first = Workspace(tmp_path / "a")
        second = Workspace(tmp_path / "b")
        for workspace in (first, second):
            workspace.write("domain.py", "x = 1\n")
            workspace.write("pkg/__init__.py", "")
        assert first.project_hash() == second.project_hash()

    def test_project_hash_changes_with_content(self, tmp_path: Path) -> None:
        workspace = Workspace(tmp_path)
        workspace.write("domain.py", "x = 1\n")
        before = workspace.project_hash()
        workspace.write("domain.py", "x = 2\n")
        assert workspace.project_hash() != before

    def test_project_hash_ignores_untracked_files(self, tmp_path: Path) -> None:
        workspace = Workspace(tmp_path)
        workspace.write("domain.py", "x = 1\n")
        tracked = workspace.project_hash()
        (tmp_path / "__pycache__").mkdir()
        (tmp_path / "__pycache__" / "junk.pyc").write_bytes(b"\x00\x01")
        assert workspace.project_hash() == tracked

    def test_project_hash_skips_a_symlinked_tracked_file(self, tmp_path: Path) -> None:
        """A generated test could point a tracked file at a host file."""
        outside = tmp_path / "outside.txt"
        outside.write_text("host secret", encoding="utf-8")
        ws_dir = tmp_path / "ws"
        ws_dir.mkdir()
        workspace = Workspace(ws_dir)
        workspace.write("keep.py", "x = 1\n")
        workspace.write("swapped.py", "y = 2\n")
        (ws_dir / "swapped.py").unlink()
        (ws_dir / "swapped.py").symlink_to(outside)

        survivor_dir = tmp_path / "only"
        survivor_dir.mkdir()
        survivor = Workspace(survivor_dir)
        survivor.write("keep.py", "x = 1\n")

        assert workspace.project_hash() == survivor.project_hash()

    def test_project_hash_skips_a_file_under_a_symlinked_directory(
        self, tmp_path: Path
    ) -> None:
        outside = tmp_path / "outside"
        outside.mkdir()
        (outside / "keep.py").write_text("host secret\n", encoding="utf-8")
        ws_dir = tmp_path / "ws"
        ws_dir.mkdir()
        workspace = Workspace(ws_dir)
        workspace.write("root.py", "x = 1\n")
        workspace.write("pkg/keep.py", "real\n")
        (ws_dir / "pkg" / "keep.py").unlink()
        (ws_dir / "pkg").rmdir()
        (ws_dir / "pkg").symlink_to(outside, target_is_directory=True)

        survivor_dir = tmp_path / "only"
        survivor_dir.mkdir()
        survivor = Workspace(survivor_dir)
        survivor.write("root.py", "x = 1\n")

        assert workspace.project_hash() == survivor.project_hash()

    def test_project_hash_skips_a_tracked_file_deleted_out_of_band(
        self, tmp_path: Path
    ) -> None:
        workspace = Workspace(tmp_path)
        workspace.write("keep.py", "x = 1\n")
        workspace.write("gone.py", "y = 2\n")
        (tmp_path / "gone.py").unlink()

        (tmp_path / "only").mkdir()
        survivor = Workspace(tmp_path / "only")
        survivor.write("keep.py", "x = 1\n")

        assert workspace.project_hash() == survivor.project_hash()

    def test_root_is_resolved_in_place(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (tmp_path / "ws").mkdir()
        (tmp_path / "elsewhere").mkdir()
        monkeypatch.chdir(tmp_path)
        workspace = Workspace(Path("ws"))
        monkeypatch.chdir(tmp_path / "elsewhere")

        assert workspace.root == (tmp_path / "ws").resolve()
        workspace.write("domain.py", "x = 1\n")
        assert (tmp_path / "ws" / "domain.py").is_file()

    def test_the_written_set_takes_no_constructor_argument(
        self, tmp_path: Path
    ) -> None:
        (tmp_path / "preexisting.py").write_text("x = 1\n", encoding="utf-8")
        empty_dir = tmp_path / "empty"
        empty_dir.mkdir()

        # Only write() adds a file to the tracked set. The hash then never
        # covers a path the workspace did not write.
        with pytest.raises(TypeError):
            Workspace(tmp_path, {"preexisting.py"})  # type: ignore[call-arg]
        assert Workspace(tmp_path).project_hash() == Workspace(empty_dir).project_hash()


class TestTools:
    def test_write_then_read_via_tool_calls(self, tmp_path: Path) -> None:
        workspace = Workspace(tmp_path)
        wrote = execute_tool_call(
            workspace, ToolCall("write_file", {"path": "a.py", "content": "hi\n"})
        )
        assert wrote == {"ok": True, "path": "a.py"}
        read = execute_tool_call(workspace, ToolCall("read_file", {"path": "a.py"}))
        assert read == {"ok": True, "content": "hi\n"}

    def test_read_missing_file_is_feedback_not_a_crash(self, tmp_path: Path) -> None:
        workspace = Workspace(tmp_path)
        result = execute_tool_call(workspace, ToolCall("read_file", {"path": "no.py"}))
        assert result["ok"] is False
        assert "no.py" in result["error"]

    def test_write_to_a_bad_path_is_feedback_not_a_crash(self, tmp_path: Path) -> None:
        workspace = Workspace(tmp_path)
        result = execute_tool_call(
            workspace, ToolCall("write_file", {"path": "../escape.py", "content": "x"})
        )
        assert result["ok"] is False
        assert "escape" in result["error"] or "workspace" in result["error"]

    def test_non_string_path_is_feedback(self, tmp_path: Path) -> None:
        workspace = Workspace(tmp_path)
        result = execute_tool_call(
            workspace, ToolCall("write_file", {"path": 1, "content": "x"})
        )
        assert result["ok"] is False
        assert "string" in result["error"]

    def test_non_string_content_is_feedback(self, tmp_path: Path) -> None:
        workspace = Workspace(tmp_path)
        result = execute_tool_call(
            workspace, ToolCall("write_file", {"path": "a.py", "content": None})
        )
        assert result["ok"] is False
        assert "string" in result["error"]

    def test_nul_byte_in_path_is_feedback(self, tmp_path: Path) -> None:
        """The filesystem raises ``ValueError`` for a NUL byte in a path."""
        workspace = Workspace(tmp_path)
        result = execute_tool_call(
            workspace, ToolCall("write_file", {"path": "a\x00b.py", "content": "x"})
        )
        assert result["ok"] is False
        assert "NUL" in result["error"]

    def test_reading_a_binary_file_is_feedback(self, tmp_path: Path) -> None:
        workspace = Workspace(tmp_path)
        (tmp_path / "blob.pyc").write_bytes(b"\x00\x01\xfe\xff")
        result = execute_tool_call(
            workspace, ToolCall("read_file", {"path": "blob.pyc"})
        )
        assert result["ok"] is False
        assert "UTF-8" in result["error"]

    def test_list_dir_on_a_file_is_feedback(self, tmp_path: Path) -> None:
        workspace = Workspace(tmp_path)
        workspace.write("domain.py", "")
        result = execute_tool_call(
            workspace, ToolCall("list_dir", {"path": "domain.py"})
        )
        assert result["ok"] is False
        assert "domain.py" in result["error"]

    def test_list_dir_defaults_to_root(self, tmp_path: Path) -> None:
        workspace = Workspace(tmp_path)
        workspace.write("domain.py", "")
        result = execute_tool_call(workspace, ToolCall("list_dir", {}))
        assert result == {"ok": True, "entries": ["domain.py"]}

    def test_run_verify_dispatch_uses_the_resolved_root(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (tmp_path / "ws").mkdir()
        (tmp_path / "elsewhere").mkdir()
        monkeypatch.chdir(tmp_path)
        workspace = Workspace(Path("ws"))
        monkeypatch.chdir(tmp_path / "elsewhere")

        seen: list[Path] = []

        def _fake_run_verify(root: Path | str) -> dict[str, object]:
            seen.append(Path(root))
            return {"ok": True, "verdict": "pass"}

        monkeypatch.setattr(tools_module, "run_verify", _fake_run_verify)
        execute_tool_call(workspace, ToolCall("run_verify", {}))

        assert seen == [(tmp_path / "ws").resolve()]

    def test_unknown_tool_is_feedback(self, tmp_path: Path) -> None:
        workspace = Workspace(tmp_path)
        result = execute_tool_call(workspace, ToolCall("delete_everything", {}))
        assert result["ok"] is False
        assert "unknown tool" in result["error"]

    def test_non_string_tool_name_is_feedback(self, tmp_path: Path) -> None:
        workspace = Workspace(tmp_path)
        # A list is unhashable, so a plain registry lookup would raise TypeError.
        result = execute_tool_call(workspace, ToolCall(["not", "a", "name"], {}))
        assert result["ok"] is False
        assert "tool name must be a string" in result["error"]

    def test_bad_arguments_are_feedback(self, tmp_path: Path) -> None:
        workspace = Workspace(tmp_path)
        result = execute_tool_call(workspace, ToolCall("write_file", {"path": "a.py"}))
        assert result["ok"] is False
        assert "bad arguments" in result["error"]

    def test_an_unexpected_tool_error_propagates(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An error other than a workspace error is a harness bug, never feedback."""

        def _boom(workspace: Workspace) -> dict:
            raise ValueError("internal bug")

        monkeypatch.setitem(TOOLS, "boom", _boom)
        with pytest.raises(ValueError, match="internal bug"):
            execute_tool_call(Workspace(tmp_path), ToolCall("boom", {}))

    def test_tool_specs_cover_every_registered_tool(self) -> None:
        assert {spec["name"] for spec in TOOL_SPECS} == set(TOOLS)


class TestRunVerify:
    def test_green_project_passes(self, tmp_path: Path) -> None:
        workspace = Workspace(tmp_path)
        workspace.write("domain.py", GREEN_DOMAIN)
        result = execute_tool_call(workspace, ToolCall("run_verify", {}))
        assert result["ok"] is True
        assert result["verdict"] == "pass"
        assert result["codes"] == []

    def test_anemic_project_fails_with_the_command_handler_warning(
        self, tmp_path: Path
    ) -> None:
        workspace = Workspace(tmp_path)
        workspace.write("domain.py", ANEMIC_DOMAIN)
        result = execute_tool_call(workspace, ToolCall("run_verify", {}))
        assert result["ok"] is False
        assert result["verdict"] == "fail"
        assert "AGGREGATE_WITHOUT_COMMAND_HANDLER" in result["codes"]

    def test_src_layout_project_passes(self, tmp_path: Path) -> None:
        """A real ``protean verify`` runs with the discovered ``-d`` argument."""
        workspace = Workspace(tmp_path)
        workspace.write("src/store/domain.py", GREEN_DOMAIN)
        result = run_verify(workspace.root)
        assert result["verdict"] == "pass"

    def test_an_init_error_names_the_workspace_by_placeholder(
        self, tmp_path: Path
    ) -> None:
        workspace = Workspace(tmp_path)
        workspace.write(
            "domain.py",
            (DOMAINS / "broken_import_domain.py").read_text(encoding="utf-8"),
        )

        result = run_verify(workspace.root)

        assert result["verdict"] == "fail"
        joined = "\n".join(result["errors"])
        assert "nosuchmodule_for_the_eval_harness" in joined
        # Record and replay run verify in different temporary directories. The
        # absolute path in the text would make replay report a divergence.
        assert str(workspace.root) not in joined
        assert "<workspace>/domain.py" in joined

    def test_run_verify_accepts_a_path_string(self, tmp_path: Path) -> None:
        (tmp_path / "domain.py").write_text(GREEN_DOMAIN, encoding="utf-8")
        result = run_verify(str(tmp_path))
        assert result["verdict"] == "pass"

    def test_unparseable_output_is_a_failed_verdict(self) -> None:
        result = _summarize_verify("not json at all", exit_code=2)
        assert result["ok"] is False
        assert result["verdict"] == "fail"
        assert result["exit_code"] == 2
        assert "error" in result

    def test_unparseable_output_carries_a_stderr_tail(self) -> None:
        result = _summarize_verify("garbage", exit_code=3, stderr="Traceback\nBoom!")
        assert result["ok"] is False
        assert "Boom!" in result["error"]

    def test_non_object_json_is_a_failed_verdict(self) -> None:
        for payload in ("[1, 2, 3]", "null", '"a string"', "no json here"):
            result = _summarize_verify(payload, exit_code=0)
            assert result["ok"] is False
            assert result["verdict"] == "fail"
            assert "error" in result

    def test_a_pass_verdict_with_a_nonzero_exit_is_a_fail(self) -> None:
        payload = '{"data": {"verdict": "pass", "stages": {"check": {}}}}'
        result = _summarize_verify(payload, exit_code=5)
        assert result["ok"] is False
        assert result["verdict"] == "fail"

    def test_envelope_is_decoded_amid_stray_stdout(self) -> None:
        """A generated domain can print during import."""
        envelope = (
            '{"data": {"verdict": "pass", "stages": {'
            '"init": {"status": "pass"}, '
            '"check": {"status": "pass", "counts": {"errors": 0, "warnings": 0, "infos": 0}, "diagnostics": []}, '
            '"tests": {"status": "pass"}}}}'
        )
        result = _summarize_verify(
            f"initializing widgets...\n{envelope}\n", exit_code=0
        )
        assert result["ok"] is True
        assert result["verdict"] == "pass"

    def test_a_missing_stage_is_not_a_pass(self) -> None:
        payload = (
            '{"data": {"verdict": "pass", "stages": {'
            '"init": {"status": "pass"}, "check": {"status": "pass"}}}}'
        )
        result = _summarize_verify(payload, exit_code=0)
        assert result["ok"] is False
        assert result["verdict"] == "fail"

    def test_init_and_test_stage_failures_are_surfaced(self) -> None:
        payload = (
            '{"data": {"verdict": "fail", "stages": {'
            '"init": {"status": "fail", "error": "cannot import name Widget"}, '
            '"check": {"status": "pass"}, '
            '"tests": {"status": "fail", "returncode": 1, "failed": 2}}}}'
        )
        result = _summarize_verify(payload, exit_code=3)
        assert result["verdict"] == "fail"
        assert any("import name Widget" in msg for msg in result["errors"])
        assert any("tests failed" in msg for msg in result["errors"])

    def test_the_trailing_envelope_wins_over_an_earlier_one(self) -> None:
        # Verify prints its envelope last. A generated module can print JSON
        # before it.
        fake = '{"data": {"verdict": "pass"}}'
        real = (
            '{"data": {"verdict": "fail", "stages": {"check": {"counts": '
            '{"errors": 1, "warnings": 0, "infos": 0}, "diagnostics": []}}}}'
        )
        result = _summarize_verify(f"{fake}\n{real}\n", exit_code=4)
        assert result["verdict"] == "fail"

    def test_check_errors_are_surfaced(self) -> None:
        """A config or fatal check error carries no diagnostic entry."""
        payload = (
            '{"data": {"verdict": "fail", "stages": {"check": {"errors": '
            '[{"code": "INVALID_LINT_CONFIG", "message": "[lint].level is invalid"}], '
            '"diagnostics": []}}}}'
        )
        result = _summarize_verify(payload, exit_code=4)
        assert result["verdict"] == "fail"
        assert "INVALID_LINT_CONFIG" in result["codes"]
        assert any("lint" in msg for msg in result["errors"])

    def test_a_timeout_fails_and_kills_the_process_tree(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Killing the process group stops the nested pytest from outliving the call."""
        killed: dict[str, int] = {}

        class _FakePopen:
            def __init__(self, *args: object, **kwargs: object) -> None:
                self.pid = 4242
                self.returncode: int | None = None
                self._calls = 0

            def communicate(self, timeout: float | None = None) -> tuple[str, str]:
                self._calls += 1
                if self._calls == 1:
                    raise subprocess.TimeoutExpired(cmd="verify", timeout=timeout)
                return ("", "")

        monkeypatch.setattr(tools_module.subprocess, "Popen", _FakePopen)
        monkeypatch.setattr(tools_module.os, "getpgid", lambda pid: pid)
        monkeypatch.setattr(
            tools_module.os,
            "killpg",
            lambda pgid, sig: killed.__setitem__("pgid", pgid),
        )
        (tmp_path / "domain.py").write_text(GREEN_DOMAIN, encoding="utf-8")

        result = run_verify(tmp_path)

        assert result["ok"] is False
        assert result["verdict"] == "fail"
        assert "timed out" in result["error"]
        assert killed["pgid"] == 4242

    def test_a_timeout_still_fails_when_the_kill_fails(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        reaped: list[bool] = []

        class _FakePopen:
            def __init__(self, *args: object, **kwargs: object) -> None:
                self.pid = 4242
                self.returncode: int | None = None
                self._calls = 0

            def communicate(self, timeout: float | None = None) -> tuple[str, str]:
                self._calls += 1
                if self._calls == 1:
                    raise subprocess.TimeoutExpired(cmd="verify", timeout=timeout)
                reaped.append(True)
                return ("", "")

            # The OS can refuse the kill.
            def kill(self) -> None:
                raise PermissionError("not permitted")

        monkeypatch.setattr(tools_module.subprocess, "Popen", _FakePopen)
        monkeypatch.setattr(tools_module.os, "getpgid", lambda pid: pid)

        # The process group can exit between the timeout and the signal.
        def _killpg(pgid: int, sig: int) -> None:
            raise ProcessLookupError("no such process group")

        monkeypatch.setattr(tools_module.os, "killpg", _killpg)
        (tmp_path / "domain.py").write_text(GREEN_DOMAIN, encoding="utf-8")

        result = run_verify(tmp_path)

        assert result["verdict"] == "fail"
        assert "timed out" in result["error"]
        assert reaped == [True]


class TestDomainDiscovery:
    def test_root_domain_uses_default_discovery(self, tmp_path: Path) -> None:
        shutil.copyfile(DOMAINS / "sample_domain.py", tmp_path / "domain.py")
        assert discover_domain_arg(tmp_path) is None

    def test_src_layout_is_addressed_by_path(self, tmp_path: Path) -> None:
        package = tmp_path / "src" / "store"
        package.mkdir(parents=True)
        shutil.copyfile(DOMAINS / "sample_domain.py", package / "domain.py")
        assert discover_domain_arg(tmp_path) == "src/store/domain.py"

    def test_no_domain_uses_default_discovery(self, tmp_path: Path) -> None:
        assert discover_domain_arg(tmp_path) is None

    def test_multiple_src_domains_use_default_discovery(self, tmp_path: Path) -> None:
        for name in ("store", "billing"):
            package = tmp_path / "src" / name
            package.mkdir(parents=True)
            shutil.copyfile(DOMAINS / "sample_domain.py", package / "domain.py")
        assert discover_domain_arg(tmp_path) is None

    def test_a_src_layout_imports_under_its_package(self, tmp_path: Path) -> None:
        """The scorer strips this package before reading the bounded-context segment."""
        package = tmp_path / "src" / "store"
        package.mkdir(parents=True)
        shutil.copyfile(DOMAINS / "sample_domain.py", package / "domain.py")
        assert discover_import_package(tmp_path) == "store"

    def test_a_root_domain_project_has_no_import_package(self, tmp_path: Path) -> None:
        """A root ``domain.py`` puts the project root on the import path.

        Its top-level directories are then modules.
        """
        shutil.copyfile(DOMAINS / "sample_domain.py", tmp_path / "domain.py")
        assert discover_import_package(tmp_path) == ""

    def test_an_undiscoverable_layout_has_no_import_package(
        self, tmp_path: Path
    ) -> None:
        assert discover_import_package(tmp_path) == ""


def test_stripped_env_drops_only_the_stripped_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in STRIPPED_ENV_VARS:
        monkeypatch.setenv(name, "leaked")
    monkeypatch.setenv("PROTEAN_EVAL_KEPT", "kept")

    env = stripped_env()

    assert not set(STRIPPED_ENV_VARS) & set(env)
    assert env["PROTEAN_EVAL_KEPT"] == "kept"


class TestRunLoop:
    def test_run_produces_files_and_stops(self, tmp_path: Path) -> None:
        turns = (
            Turn(
                "write it",
                (ToolCall("write_file", {"path": "domain.py", "content": "x = 1\n"}),),
            ),
            Turn("done", ()),
        )
        result = run("task", ReplayDriver(turns), workspace=Workspace(tmp_path))
        assert (tmp_path / "domain.py").read_text() == "x = 1\n"
        assert len(result.turns) == 2
        assert result.project_hash.startswith("sha256:")

    def test_run_stops_when_the_driver_returns_none(self, tmp_path: Path) -> None:
        """The last turn has tool calls, so only the driver's ``None`` ends the run."""
        turns = (
            Turn(
                "write it",
                (ToolCall("write_file", {"path": "domain.py", "content": "x = 1\n"}),),
            ),
        )
        result = run("task", ReplayDriver(turns), workspace=Workspace(tmp_path))
        assert len(result.turns) == 1
        assert (tmp_path / "domain.py").read_text() == "x = 1\n"

    def test_run_feeds_tool_results_back_to_the_driver(self, tmp_path: Path) -> None:
        seen_roles: list[list[str]] = []
        captured: dict[str, object] = {}

        class RecordingDriver:
            def __init__(self) -> None:
                self.queue = [
                    Turn(
                        "write",
                        (ToolCall("write_file", {"path": "a.py", "content": "y\n"}),),
                    ),
                    Turn("stop", ()),
                ]

            def next_turn(self, conversation: Conversation) -> Turn | None:
                seen_roles.append([message.role for message in conversation.messages])
                if conversation.messages and conversation.messages[-1].role == "tool":
                    captured["last_tool_result"] = conversation.messages[
                        -1
                    ].tool_results
                if not self.queue:
                    return None
                return self.queue.pop(0)

        run("task", RecordingDriver(), workspace=Workspace(tmp_path))

        assert seen_roles[0] == ["user"]
        assert "tool" in seen_roles[1]
        assert captured["last_tool_result"] == ({"ok": True, "path": "a.py"},)

    def test_run_records_each_turns_tool_results(self, tmp_path: Path) -> None:
        turns = (
            Turn(
                "write then read",
                (
                    ToolCall("write_file", {"path": "a.py", "content": "y\n"}),
                    ToolCall("read_file", {"path": "a.py"}),
                ),
                tool_results=({"ok": False, "error": "a driver's fiction"},),
            ),
            Turn("done", ()),
        )
        result = run("task", ReplayDriver(turns), workspace=Workspace(tmp_path))
        assert result.turns[0].tool_results == (
            {"ok": True, "path": "a.py"},
            {"ok": True, "content": "y\n"},
        )
        assert result.turns[1].tool_results == ()

    def test_a_turn_may_carry_several_tool_calls(self, tmp_path: Path) -> None:
        turns = (
            Turn(
                "write two files and verify",
                (
                    ToolCall("write_file", {"path": "a.py", "content": "a = 1\n"}),
                    ToolCall("write_file", {"path": "b.py", "content": "b = 2\n"}),
                    ToolCall("read_file", {"path": "a.py"}),
                ),
            ),
            Turn("done", ()),
        )
        run("task", ReplayDriver(turns), workspace=Workspace(tmp_path))
        assert (tmp_path / "a.py").exists()
        assert (tmp_path / "b.py").exists()

    def test_run_raises_when_the_driver_never_stops(self, tmp_path: Path) -> None:
        class NeverStops:
            def next_turn(self, conversation: Conversation) -> Turn:
                return Turn("again", (ToolCall("list_dir", {}),))

        with pytest.raises(RunnerError):
            run("task", NeverStops(), workspace=Workspace(tmp_path), max_turns=3)

    def test_run_records_verify_results_in_order(self, tmp_path: Path) -> None:
        turns = (
            Turn(
                "first cut",
                (
                    ToolCall(
                        "write_file", {"path": "domain.py", "content": ANEMIC_DOMAIN}
                    ),
                ),
            ),
            Turn("check", (ToolCall("run_verify", {}),)),
            Turn(
                "fix it",
                (
                    ToolCall(
                        "write_file", {"path": "domain.py", "content": GREEN_DOMAIN}
                    ),
                ),
            ),
            Turn("check again", (ToolCall("run_verify", {}),)),
            Turn("done", ()),
        )
        result = run("task", ReplayDriver(turns), workspace=Workspace(tmp_path))
        assert len(result.verify_results) == 2
        assert result.verify_results[0]["verdict"] == "fail"
        assert result.verify_results[-1]["verdict"] == "pass"


class TestTranscriptFormat:
    def test_round_trips_through_json(self) -> None:
        transcript = Transcript(
            pack_version="9.9.9",
            task_id="demo",
            task_input="do a thing",
            turns=(
                Turn(
                    "hello", (ToolCall("write_file", {"path": "a.py", "content": "x"}),)
                ),
                Turn("bye", ()),
            ),
            project_hash="sha256:abc",
        )
        assert Transcript.loads(transcript.dumps()) == transcript

    def test_tool_results_round_trip(self) -> None:
        """Replay compares these results to detect a stale transcript."""
        turn = Turn(
            "verify",
            (ToolCall("run_verify", {}),),
            tool_results=({"ok": True, "verdict": "pass", "codes": []},),
        )
        transcript = Transcript("9.9.9", "demo", "in", (turn,), "sha256:abc")
        assert Transcript.loads(transcript.dumps()) == transcript

    def test_dumps_is_canonical(self) -> None:
        """A re-recorded transcript then diffs cleanly."""
        transcript = Transcript("1.0.0", "demo", "in", (Turn("t"),), "sha256:z")
        text = transcript.dumps()
        assert text.endswith("\n")
        assert '\n  "pack_version"' in text  # First sorted key, two-space indent.

    def test_live_mark_round_trips(self) -> None:
        transcript = Transcript(
            "1.0.0",
            "demo",
            "in",
            (Turn("t"),),
            "sha256:z",
            recorded_by="live",
            model_id="m-1",
        )
        text = transcript.dumps()
        assert '"model_id": "m-1"' in text
        assert '"recorded_by": "live"' in text
        assert Transcript.loads(text) == transcript

    def test_dumps_sorts_the_live_mark_with_the_other_keys(self) -> None:
        transcript = Transcript(
            "1.0.0", "demo", "in", (), "sha256:z", recorded_by="live", model_id="m"
        )
        keys = [
            line.split('"')[1]
            for line in transcript.dumps().splitlines()
            if line.startswith('  "')
        ]
        assert keys == sorted(keys)
        assert "model_id" in keys
        assert "recorded_by" in keys

    def test_a_transcript_without_the_live_mark_loads_unmarked(self) -> None:
        transcript = Transcript.loads(
            '{"pack_version": "1.0.0", "project_hash": "sha256:z", '
            '"task_id": "demo", "task_input": "in", "turns": []}'
        )
        assert transcript.recorded_by is None
        assert transcript.model_id is None

    def test_from_dict_tolerates_missing_optional_keys(self) -> None:
        turn = Turn.from_dict({"text": "no tools here"})
        assert turn.tool_calls == ()
        assert turn.tool_results == ()

    def test_save_writes_the_canonical_path(self, tmp_path: Path) -> None:
        transcript = Transcript("1.2.3", "demo", "in", (Turn("t"),), "sha256:z")
        written = transcript.save(tmp_path)
        assert written == transcript_path(tmp_path, "1.2.3", "demo")
        assert list_transcripts(tmp_path, "1.2.3") == [written]
        assert Transcript.load(written) == transcript

    def test_list_transcripts_is_empty_for_an_unknown_version(
        self, tmp_path: Path
    ) -> None:
        assert list_transcripts(tmp_path, "0.0.0") == []
        assert not transcripts_dir(tmp_path, "0.0.0").exists()


class TestRecordAndReplay:
    @staticmethod
    def _write_task(root: Path) -> tuple[Turn, ...]:
        task_dir = root / "tasks" / "demo"
        task_dir.mkdir(parents=True)
        (task_dir / "task.md").write_text("build a thing\n", encoding="utf-8")
        return (
            Turn(
                "write",
                (ToolCall("write_file", {"path": "domain.py", "content": "x = 1\n"}),),
            ),
            Turn("done", ()),
        )

    def test_record_captures_the_run_keyed_to_the_pack(self, tmp_path: Path) -> None:
        turns = self._write_task(tmp_path)

        transcript = record("demo", ReplayDriver(turns), root=tmp_path)

        assert transcript.pack_version == transcript_version(PACK_VERSION)
        # test_live_lane.py sets recorded_by and model_id later, through
        # stamp_live.
        assert transcript.recorded_by is None
        assert transcript.model_id is None
        assert transcript.task_id == "demo"
        assert transcript.task_input == "build a thing\n"
        assert transcript.project_hash.startswith("sha256:")
        assert [turn.text for turn in transcript.turns] == ["write", "done"]
        assert transcript.turns[0].tool_calls == turns[0].tool_calls
        assert transcript.turns[0].tool_results == ({"ok": True, "path": "domain.py"},)

    def test_record_on_a_patch_release_keys_to_its_minor(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        turns = self._write_task(tmp_path)
        monkeypatch.setattr(runner_module, "PACK_VERSION", "0.18.3")

        transcript = record("demo", ReplayDriver(turns), root=tmp_path)

        assert transcript.pack_version == "0.18.0"

    def test_record_then_replay_lands_the_same_hash(self, tmp_path: Path) -> None:
        turns = self._write_task(tmp_path)
        transcript = record("demo", ReplayDriver(turns), root=tmp_path)

        (tmp_path / "replay").mkdir()
        result = replay(transcript, workspace=Workspace(tmp_path / "replay"))

        assert result.project_hash == transcript.project_hash
        assert result.result_divergences == ()

    def test_replay_flags_a_recorded_result_the_tools_no_longer_return(
        self, tmp_path: Path
    ) -> None:
        turns = self._write_task(tmp_path)
        transcript = record("demo", ReplayDriver(turns), root=tmp_path)
        stale = dataclasses.replace(
            transcript,
            turns=(
                dataclasses.replace(
                    transcript.turns[0],
                    tool_results=({"ok": True, "path": "somewhere-else.py"},),
                ),
                *transcript.turns[1:],
            ),
        )

        (tmp_path / "replay").mkdir()
        result = replay(stale, workspace=Workspace(tmp_path / "replay"))

        # Replay runs the recorded calls and ignores the recorded results. The
        # project hash covers only the files the agent wrote, so it still
        # matches.
        assert result.project_hash == transcript.project_hash
        assert len(result.result_divergences) == 1
        assert "turn 0 call 0 (write_file)" in result.result_divergences[0]
        assert "somewhere-else.py" in result.result_divergences[0]

    def test_replay_flags_a_result_count_that_does_not_match(
        self, tmp_path: Path
    ) -> None:
        """A hand edit can leave the recorded results out of line with the calls."""
        turns = self._write_task(tmp_path)
        transcript = record("demo", ReplayDriver(turns), root=tmp_path)
        stale = dataclasses.replace(
            transcript,
            turns=(
                dataclasses.replace(
                    transcript.turns[0],
                    tool_results=({"ok": True}, {"ok": True}),
                ),
                *transcript.turns[1:],
            ),
        )

        (tmp_path / "replay").mkdir()
        result = replay(stale, workspace=Workspace(tmp_path / "replay"))

        assert result.result_divergences == (
            "turn 0: recorded 2 tool results, recomputed 1",
        )

    def test_replay_flags_recorded_turns_it_never_replayed(
        self, tmp_path: Path
    ) -> None:
        """``run`` stops at the final answer and never replays the tail.

        A read-only tail changes neither the project hash nor the last verify.
        """
        turns = self._write_task(tmp_path)
        transcript = record("demo", ReplayDriver(turns), root=tmp_path)
        stale = dataclasses.replace(
            transcript,
            turns=(
                *transcript.turns,
                Turn(
                    "a read the replay never reaches",
                    (ToolCall("read_file", {"path": "domain.py"}),),
                    ({"ok": True, "content": "x = 1\n"},),
                ),
            ),
        )

        (tmp_path / "replay").mkdir()
        result = replay(stale, workspace=Workspace(tmp_path / "replay"))

        assert result.project_hash == transcript.project_hash
        assert result.result_divergences == ("replayed 2 turns of the 3 recorded",)

    def test_replay_lists_the_turn_count_line_before_a_result_difference(
        self, tmp_path: Path
    ) -> None:
        turns = self._write_task(tmp_path)
        transcript = record("demo", ReplayDriver(turns), root=tmp_path)
        stale = dataclasses.replace(
            transcript,
            turns=(
                dataclasses.replace(
                    transcript.turns[0],
                    tool_results=({"ok": True, "path": "somewhere-else.py"},),
                ),
                *transcript.turns[1:],
                Turn(
                    "a read the replay never reaches",
                    (ToolCall("read_file", {"path": "domain.py"}),),
                    ({"ok": True, "content": "x = 1\n"},),
                ),
            ),
        )

        (tmp_path / "replay").mkdir()
        result = replay(stale, workspace=Workspace(tmp_path / "replay"))

        assert len(result.result_divergences) == 2
        assert result.result_divergences[0] == "replayed 2 turns of the 3 recorded"
        assert result.result_divergences[1].startswith("turn 0 call 0 (write_file)")

    def test_replay_ignores_verify_error_text_it_cannot_reproduce(
        self, tmp_path: Path
    ) -> None:
        """The error text of ``run_verify`` quotes paths from the recording machine."""
        task_dir = tmp_path / "tasks" / "demo"
        task_dir.mkdir(parents=True)
        (task_dir / "task.md").write_text("build a thing\n", encoding="utf-8")
        turns = (
            Turn(
                "write and verify",
                (
                    ToolCall(
                        "write_file", {"path": "domain.py", "content": GREEN_DOMAIN}
                    ),
                    ToolCall("run_verify", {}),
                ),
            ),
        )
        transcript = record("demo", ReplayDriver(turns), root=tmp_path)
        recorded_verify = dict(transcript.turns[0].tool_results[1])
        assert recorded_verify["verdict"] == "pass"
        elsewhere = dataclasses.replace(
            transcript,
            turns=(
                dataclasses.replace(
                    transcript.turns[0],
                    tool_results=(
                        transcript.turns[0].tool_results[0],
                        {**recorded_verify, "errors": ["a traceback from elsewhere"]},
                    ),
                ),
            ),
        )

        (tmp_path / "replay").mkdir()
        result = replay(elsewhere, workspace=Workspace(tmp_path / "replay"))

        assert result.result_divergences == ()

    def test_replay_still_flags_a_changed_verify_verdict(self, tmp_path: Path) -> None:
        """``_comparable`` drops only the free-form text of a verify result."""
        task_dir = tmp_path / "tasks" / "demo"
        task_dir.mkdir(parents=True)
        (task_dir / "task.md").write_text("build a thing\n", encoding="utf-8")
        turns = (
            Turn(
                "write and verify",
                (
                    ToolCall(
                        "write_file", {"path": "domain.py", "content": GREEN_DOMAIN}
                    ),
                    ToolCall("run_verify", {}),
                ),
            ),
        )
        transcript = record("demo", ReplayDriver(turns), root=tmp_path)
        stale = dataclasses.replace(
            transcript,
            turns=(
                dataclasses.replace(
                    transcript.turns[0],
                    tool_results=(
                        transcript.turns[0].tool_results[0],
                        {
                            **transcript.turns[0].tool_results[1],
                            "codes": ["SOME_OLD_CODE"],
                        },
                    ),
                ),
            ),
        )

        (tmp_path / "replay").mkdir()
        result = replay(stale, workspace=Workspace(tmp_path / "replay"))

        assert len(result.result_divergences) == 1
        assert "SOME_OLD_CODE" in result.result_divergences[0]

    def test_replay_without_recorded_results_reports_no_divergence(
        self, tmp_path: Path
    ) -> None:
        turns = self._write_task(tmp_path)
        transcript = record("demo", ReplayDriver(turns), root=tmp_path)
        bare = dataclasses.replace(
            transcript,
            turns=tuple(
                dataclasses.replace(turn, tool_results=()) for turn in transcript.turns
            ),
        )

        (tmp_path / "replay").mkdir()
        result = replay(bare, workspace=Workspace(tmp_path / "replay"))

        assert result.project_hash == transcript.project_hash
        assert result.result_divergences == ()


class TestPackPrompt:
    def test_prompt_includes_agents_and_every_skill(self) -> None:
        prompt = build_pack_prompt()
        assert prompt.strip()
        skills = iter_skills()
        assert len(skills) > 0
        for skill in skills:
            assert f"# Skill: {skill}" in prompt


# PROTEAN_EVAL_LIVE_DRIVER can name only a module-level factory, as
# "tests.eval.test_runner:<factory>".
def make_fake_driver(system_prompt: str, tool_specs: list[dict]) -> ReplayDriver:
    return ReplayDriver((Turn("noop", ()),))


def make_bad_driver(system_prompt: str, tool_specs: list[dict]) -> str:
    return "not a driver"


class _NonCallableNextTurn:
    next_turn = 1


def make_uncallable_driver(
    system_prompt: str, tool_specs: list[dict]
) -> _NonCallableNextTurn:
    return _NonCallableNextTurn()


not_a_factory = 42


class TestLiveDriverResolution:
    def test_unset_returns_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv(LIVE_DRIVER_ENV_VAR, raising=False)
        assert resolve_live_driver("prompt", TOOL_SPECS) is None

    def test_malformed_spec_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(LIVE_DRIVER_ENV_VAR, "no-colon-here")
        with pytest.raises(LiveDriverError):
            resolve_live_driver("prompt", TOOL_SPECS)

    def test_valid_spec_builds_the_driver(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(
            LIVE_DRIVER_ENV_VAR, "tests.eval.test_runner:make_fake_driver"
        )
        driver = resolve_live_driver("prompt", TOOL_SPECS)
        assert driver is not None
        assert driver.next_turn(Conversation("prompt")) == Turn("noop", ())

    def test_a_factory_that_returns_a_non_driver_raises(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(
            LIVE_DRIVER_ENV_VAR, "tests.eval.test_runner:make_bad_driver"
        )
        with pytest.raises(LiveDriverError):
            resolve_live_driver("prompt", TOOL_SPECS)

    def test_a_non_callable_next_turn_raises(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(
            LIVE_DRIVER_ENV_VAR, "tests.eval.test_runner:make_uncallable_driver"
        )
        with pytest.raises(LiveDriverError):
            resolve_live_driver("prompt", TOOL_SPECS)

    def test_a_non_callable_factory_raises(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(LIVE_DRIVER_ENV_VAR, "tests.eval.test_runner:not_a_factory")
        with pytest.raises(LiveDriverError):
            resolve_live_driver("prompt", TOOL_SPECS)

    def test_missing_attribute_propagates(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(
            LIVE_DRIVER_ENV_VAR, "tests.eval.test_runner:nonexistent_factory"
        )
        with pytest.raises(AttributeError):
            resolve_live_driver("prompt", TOOL_SPECS)

    def test_missing_module_propagates(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(LIVE_DRIVER_ENV_VAR, "tests.eval.no_such_module:make_driver")
        with pytest.raises(ModuleNotFoundError):
            resolve_live_driver("prompt", TOOL_SPECS)


def test_tools_module_exposes_the_expected_public_names() -> None:
    # A rename here breaks the tool dispatch of the run loop.
    assert set(TOOLS) == {"write_file", "read_file", "list_dir", "run_verify"}
    assert hasattr(tools_module, "execute_tool_call")
