"""The tools an eval run gives the agent.

The eval compares an agent that works from context with the deterministic
``protean add`` scaffold. The agent's tools leave out ``protean add``, so the two
approaches stay separate.

Every tool returns a plain dict with ``ok`` and either its result or an ``error``
string. :func:`execute_tool_call` is the one entry point that the runner and
replay share. ``run_verify`` returns the ``protean verify`` verdict. The agent gets
the same feedback a developer gets.
"""

from __future__ import annotations

import contextlib
import inspect
import json
import os
import signal
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal, NotRequired, TypedDict

from tests.eval.discovery import discover_domain_arg, stripped_env
from tests.eval.transcript import ToolCall
from tests.eval.workspace import Workspace, WorkspaceError

__all__ = ["TOOLS", "TOOL_SPECS", "VerifyResult", "execute_tool_call", "run_verify"]


class VerifyResult(TypedDict):
    """Summary of one ``protean verify`` run.

    ``ok`` holds only when every stage passed and the process exited 0. ``codes``
    come from the check stage. ``error`` is present only when the output held no
    JSON envelope or the run timed out.
    """

    ok: bool
    verdict: Literal["pass", "fail"]
    counts: dict[str, int]
    codes: list[str]
    errors: list[str]
    exit_code: int
    error: NotRequired[str]


# The live lane runs model-generated code through pytest, and an import or a test
# can hang. The cap keeps a hung run from stalling the whole recording.
_VERIFY_TIMEOUT_SECONDS = 300

_EMPTY_COUNTS = {"errors": 0, "warnings": 0, "infos": 0}


def _tool_write_file(
    workspace: Workspace, *, path: str, content: str
) -> dict[str, Any]:
    return {"ok": True, "path": workspace.write(path, content)}


def _tool_read_file(workspace: Workspace, *, path: str) -> dict[str, Any]:
    return {"ok": True, "content": workspace.read(path)}


def _tool_list_dir(workspace: Workspace, *, path: str = ".") -> dict[str, Any]:
    return {"ok": True, "entries": workspace.list_dir(path)}


def _tool_run_verify(workspace: Workspace) -> VerifyResult:
    return run_verify(workspace.root)


TOOLS: dict[str, Callable[..., dict[str, Any]]] = {
    "write_file": _tool_write_file,
    "read_file": _tool_read_file,
    "list_dir": _tool_list_dir,
    "run_verify": _tool_run_verify,
}

# Only a live driver reads these provider-neutral schemas, and it hands them to
# its model.
TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "write_file",
        "description": "Write a text file into the project, creating parent directories. Overwrites an existing file.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Project-relative path."},
                "content": {"type": "string", "description": "The file's full text."},
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "read_file",
        "description": "Read a text file from the project.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Project-relative path."},
            },
            "required": ["path"],
        },
    },
    {
        "name": "list_dir",
        "description": "List a directory in the project. Directory entries end with '/'.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Project-relative path; defaults to the project root.",
                },
            },
            "required": [],
        },
    },
    {
        "name": "run_verify",
        "description": "Run `protean verify` on the project and return its verdict, counts, and diagnostic codes.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
]


def execute_tool_call(workspace: Workspace, call: ToolCall) -> dict[str, Any]:
    """Dispatch *call* to its tool and return the tool's result.

    An unknown tool name, an argument mismatch and a workspace error each return
    ``{"ok": False, "error": ...}``. A mismatch is a missing or unexpected key. A
    workspace error is a bad path or an I/O failure. The agent then sees a
    malformed call as feedback. An exception raised inside a tool is a bug and
    propagates.
    """
    # A non-string name can be unhashable and would raise on the dict lookup.
    if not isinstance(call.name, str):
        return {"ok": False, "error": f"tool name must be a string: {call.name!r}"}
    tool = TOOLS.get(call.name)
    if tool is None:
        return {"ok": False, "error": f"unknown tool: {call.name!r}"}
    # Binding first keeps a TypeError raised inside the tool from reading as bad
    # arguments.
    try:
        inspect.signature(tool).bind(workspace, **call.input)
    except TypeError as exc:
        return {"ok": False, "error": f"bad arguments for {call.name!r}: {exc}"}
    try:
        return tool(workspace, **call.input)
    except (WorkspaceError, OSError) as exc:
        return {"ok": False, "error": str(exc)}


def run_verify(root: Path | str) -> VerifyResult:
    """Run ``protean verify --json`` on the project at *root* and summarize it.

    A root ``domain.py`` uses the default discovery. A single
    ``src/<pkg>/domain.py`` is passed by its path, and verify resolves the domain
    the module defines. Output with no JSON envelope and a run past the timeout
    give a failed verdict. The workspace's path reads ``<workspace>`` in the error
    text, so the result is the same in any directory.

    Verify imports the domain and runs pytest, so generated code can print to
    stdout. The envelope is decoded from the output around such prints. A pass
    counts only when the process also exited 0. This harness does not defend
    against a hostile project that fakes an envelope and exits 0. That defence
    needs a sandbox.
    """
    root_path = Path(root)
    env = stripped_env()
    # `-P` keeps the workspace off this interpreter's module path, so a generated
    # `protean.py` at the root cannot shadow the framework CLI on `-m protean`.
    # The nested `python -m pytest` does not inherit the flag. That run still sees
    # the workspace, so a root-layout project's tests still import their modules.
    args = [sys.executable, "-P", "-m", "protean", "verify", "--json", "--path", "."]
    domain_arg = discover_domain_arg(root_path)
    if domain_arg is not None:
        args += ["-d", domain_arg]

    # A new session makes verify a process group, so a timeout can kill the whole
    # tree. Killing only verify would leave a hung generated test running and
    # holding the workspace.
    process = subprocess.Popen(
        args,
        cwd=root_path,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
        env=env,
        start_new_session=True,
    )
    try:
        stdout, stderr = process.communicate(timeout=_VERIFY_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        _terminate_tree(process)
        return {
            "ok": False,
            "verdict": "fail",
            "counts": dict(_EMPTY_COUNTS),
            "codes": [],
            "errors": [],
            "exit_code": -1,
            "error": f"verify timed out after {_VERIFY_TIMEOUT_SECONDS}s",
        }
    return _scrub_workspace_paths(
        _summarize_verify(stdout, process.returncode, stderr), root_path
    )


def _scrub_workspace_paths(result: VerifyResult, root: Path) -> VerifyResult:
    """Replace the workspace's absolute path with ``<workspace>`` in error text.

    An init ``ImportError`` traceback names the domain module by its full path.
    ``record`` and a replay verify in different temporary directories. With the raw
    path, the recorded and recomputed results would differ for the same turns. Each
    recording would also write the recording machine's directory layout into the
    fixture. The agent addresses files by workspace-relative paths, so it loses
    nothing.
    """
    paths = sorted({str(root), str(root.resolve())}, key=len, reverse=True)
    # A relative root (".") would match text everywhere.
    paths = [path for path in paths if Path(path).is_absolute()]

    def scrub(text: str) -> str:
        for path in paths:
            text = text.replace(path, "<workspace>")
        return text

    result["errors"] = [scrub(error) for error in result["errors"]]
    if "error" in result:
        result["error"] = scrub(result["error"])
    return result


def _terminate_tree(process: subprocess.Popen) -> None:
    """Kill the timed-out verify process and its children, then reap it.

    ``start_new_session`` made verify a group leader. On POSIX one ``killpg`` then
    stops verify and its nested pytest. Without process groups only the direct
    process dies, and a nested pytest can outlive the timeout. The harness is
    maintainer-side and runs on POSIX. The maintainer accepts that limit.

    A failed kill is swallowed, because :func:`run_verify` still has to return the
    failed ``VerifyResult`` for the timeout.
    """
    try:
        if hasattr(os, "killpg") and hasattr(os, "getpgid"):
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        else:  # pragma: no cover - exercised only on non-POSIX platforms
            process.kill()
    except OSError:
        # The tree exited between the timeout and this call, or the OS refused the
        # signal. Killing the direct process is the last option, and it can fail
        # for the same reason.
        with contextlib.suppress(OSError):
            process.kill()
    finally:
        with contextlib.suppress(subprocess.TimeoutExpired, ValueError, OSError):
            process.communicate(timeout=5)


def _decode_envelope(stdout: str) -> dict[str, Any] | None:
    """Return the last top-level JSON object in verify's stdout, or ``None``.

    A generated domain can print during import, even text that parses as JSON.
    Verify prints its envelope last, so the last object wins.
    """
    decoder = json.JSONDecoder()
    last: dict[str, Any] | None = None
    index = stdout.find("{")
    while index != -1:
        try:
            # The scan starts only at "{", so a successful decode is an object.
            candidate, end = decoder.raw_decode(stdout, index)
        except json.JSONDecodeError:
            index = stdout.find("{", index + 1)
            continue
        last = candidate
        index = stdout.find("{", max(end, index + 1))
    return last


def _summarize_verify(stdout: str, exit_code: int, stderr: str = "") -> VerifyResult:
    envelope = _decode_envelope(stdout)
    if envelope is None:
        return _unparseable_verify(exit_code, stderr)

    init, check, tests = _verify_stages(envelope)
    diagnostics = _list_at(check, "diagnostics")
    check_errors = _list_at(check, "errors")
    counts = (
        check.get("counts")
        if isinstance(check.get("counts"), dict)
        else dict(_EMPTY_COUNTS)
    )
    codes = {
        diag["code"]
        for diag in diagnostics
        if isinstance(diag, dict) and diag.get("code")
    } | {
        err["code"] for err in check_errors if isinstance(err, dict) and err.get("code")
    }

    # The top-level verdict field is ignored. A truncated envelope missing a
    # stage, or one that claims a pass with a non-zero exit, is a fail.
    passed = exit_code == 0 and all(
        stage.get("status") == "pass" for stage in (init, check, tests)
    )
    return {
        "ok": passed,
        "verdict": "pass" if passed else "fail",
        "counts": counts,
        "codes": sorted(codes),
        "errors": _stage_errors(init, check_errors, tests),
        "exit_code": exit_code,
    }


def _unparseable_verify(exit_code: int, stderr: str) -> VerifyResult:
    """Return the failed result of a verify that emitted no JSON envelope."""
    # The stderr tail makes the failure diagnosable without a manual re-run.
    detail = stderr.strip().splitlines()[-5:]
    suffix = f": {' / '.join(detail)}" if detail else ""
    return {
        "ok": False,
        "verdict": "fail",
        "counts": dict(_EMPTY_COUNTS),
        "codes": [],
        "errors": [],
        "exit_code": exit_code,
        "error": f"verify did not emit a parseable JSON envelope{suffix}",
    }


def _verify_stages(
    envelope: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    data = envelope.get("data") if isinstance(envelope.get("data"), dict) else {}
    stages = data.get("stages") if isinstance(data.get("stages"), dict) else {}

    def _stage(name: str) -> dict[str, Any]:
        stage = stages.get(name)
        return stage if isinstance(stage, dict) else {}

    return _stage("init"), _stage("check"), _stage("tests")


def _list_at(stage: dict[str, Any], key: str) -> list[Any]:
    value = stage.get(key)
    return value if isinstance(value, list) else []


def _stage_errors(
    init: dict[str, Any], check_errors: list[Any], tests: dict[str, Any]
) -> list[str]:
    """Return the error lines the agent sees from a verify run.

    An init import error (exit 3) and a failing test suite (exit 5) are feedback
    the agent can act on. They appear beside every check error message.
    """
    errors: list[str] = []
    if init.get("status") == "fail" and init.get("error"):
        errors.append(str(init["error"]))
    errors.extend(
        str(err["message"])
        for err in check_errors
        if isinstance(err, dict) and err.get("message")
    )
    if tests.get("status") == "fail":
        errors.append(
            f"tests failed (returncode {tests.get('returncode')}, "
            f"{tests.get('failed')} failed)"
        )
    return errors
