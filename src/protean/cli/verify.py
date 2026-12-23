"""The `protean verify` command, which runs init, check and tests with one verdict.

``verify`` runs the three steps a developer runs by hand to confirm a project
is healthy. It gives one verdict and a stable exit code:

1. **Init** discovers the domain and initializes it (``Domain.init``).
2. **Check** runs the domain health validation (``Domain.check``), which
   ``protean check`` also runs.
3. **Tests** runs the project's own ``pytest`` suite in the project directory.

Usage::

    # Verify the project discovered from the current directory
    protean verify

    # Explicit domain and project directory
    protean verify --domain=my_app.domain --path=.

    # Machine-readable envelope (CI-friendly)
    protean verify --json

    # Run all three stages under the ``memory`` environment
    protean verify --env memory

All three stages run under one environment, named by ``--env``.
``verify`` sets ``PROTEAN_ENV`` to it before the domain is imported,
so init and check load that config overlay. The pytest child gets the same
value. A ``PROTEAN_ENV`` exported in the shell does not change the config any
stage loads. ``run_verify`` restores the caller's value when it returns.
``verify`` sets up logging before the stages run. The shell's value thus still
picks the default log level and format.

With ``--json``, the command prints the shared CLI envelope (see
:mod:`protean.cli.result`). The verdict and per-stage tree go under ``data``.
The check-stage diagnostics go at the top level. ``status`` is ``"pass"``,
``"fail"`` or ``"error"``.

Exit codes follow the CLI-wide convention in :mod:`protean.cli.result`, and
each stage has a fixed code. In order of precedence:

    0: init, check and tests all pass
    2: a usage error. The domain was not found, ``--path`` is not a
       directory, or ``--env`` is blank.
    3: the domain was found but failed to initialize
    4: check failed (a malformed ``[lint]`` config, or findings at or above
       the ``[lint].level`` floor)
    5: tests failed

Click's argument parser rejects a malformed command line (an unknown flag, a
missing option value) before ``verify`` runs. It exits ``2``, the same code as
a usage error. The codes above apply once ``verify`` itself starts running.

The check stage honours ``[lint].level`` (default ``"warn"``), the severity
floor ``protean check`` uses. ``"error"`` gates on errors only, ``"warn"`` also
gates on warnings, and ``"info"`` gates on any finding. The stage also
validates the ``[lint]`` config the way ``protean check`` does. ``verify``
calls ``Domain.check`` directly, whose IR build swallows the
``ConfigurationError`` a bad ``[lint]`` block raises, so without this
validation a malformed config would read as a false green.

``verify`` owns its exit-code contract, so it skips the
``handle_cli_exceptions`` decorator that ``check`` and the other commands use.
It catches load and init failures itself and maps them to the codes above.

:func:`run_verify` runs the three stages and returns a :class:`VerifyResult`
without printing or raising ``typer.Exit``. The ``verify`` command prints the
result as a table or a JSON envelope and exits. A caller such as ``protean new
--from-model`` calls ``run_verify`` and maps ``result.exit_code`` itself.
"""

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from typing import Annotated, Any

import typer
from rich import print
from rich.console import Console
from rich.markup import escape

from protean.cli.result import (
    EnvelopeStatus,
    build_envelope,
    route_logs_to_stderr,
    stdout_to_stderr,
)
from protean.exceptions import NoDomainException
from protean.utils.domain_discovery import derive_domain

# Usage takes 2, the CLI-wide convention and Click's default, so the stage
# classes start at 3.
_EXIT_OK = 0
_EXIT_USAGE = 2
_EXIT_INIT = 3
_EXIT_CHECK = 4
_EXIT_TESTS = 5

# Error lines write to stderr so ``--json`` keeps stdout to the envelope alone.
_ERR_CONSOLE = Console(stderr=True)

# pytest returns 5 when it collected no tests. The tests stage counts that as a
# pass, because a project may have no tests yet, and init and check still ran.
# The envelope records the returncode, so a consumer can tell "no tests" from
# "tests passed".
_PYTEST_NO_TESTS = 5

# A best-effort parse of pytest's summary line ("2 passed", "1 failed, 3
# passed"). The tests stage takes pass or fail from the subprocess returncode.
# Only the final summary line counts, because earlier output (a failure message
# such as "port 15432 failed", a ``-ra`` skip reason) can carry the same "<N>
# passed" or "<N> failed" text. The line may sit inside a ``=====`` banner and
# end with an "(h:mm:ss)" or "(1 day, h:mm:ss)" suffix on long runs. The body
# must follow pytest's stats grammar ("<N> <word>, ..." or "no tests ran"), so a
# later plugin line such as "Finished in 3s" never matches.
_SUMMARY_RE = re.compile(
    r"^=*\s*(?P<body>\d+ [a-z]+(?:, \d+ [a-z]+)*|no tests ran)"
    r" in \d+(?:\.\d+)?s(?:\s*\([^)]*\))?\s*=*$"
)
_PASSED_RE = re.compile(r"\b(\d+) passed")
_FAILED_RE = re.compile(r"\b(\d+) failed")
# A project that forces ``--color=yes`` wraps the summary in ANSI escapes.
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")

_STAGES = ("init", "check", "tests")

# ``check.py`` holds the same set of ``[lint].level`` values in ``_LINT_LEVELS``.
_LINT_LEVELS = frozenset({"error", "warn", "info"})


@dataclass
class VerifyResult:
    """Outcome of a verify run, which the ``verify`` command prints and exits with.

    Attributes:
        stages: The per-stage tree (init, check, tests) that the envelope and the
            human table read.
        exit_code: The code the command exits with (0, 2, 3, 4 or 5).
        status: The envelope status: ``"pass"`` when all stages pass, ``"fail"``
            for a detected failure, and ``"error"`` for a usage error caught
            before any stage ran.
        tests_output: The raw pytest output, which only the human table uses.
        error_line: The red line the command prints to stderr, or empty.
        envelope_error: The ``data.error`` value: the usage-error message when no
            stage carries it, otherwise empty.
    """

    stages: dict[str, dict[str, Any]]
    exit_code: int
    status: EnvelopeStatus
    tests_output: str = ""
    error_line: str = ""
    envelope_error: str = ""


def run_verify(domain: str, path: str, env: str = "test") -> VerifyResult:
    """Run init, check and tests and return the result, without printing or exiting.

    Discovers and initializes the domain, runs ``Domain.check``, runs the
    project's pytest suite in ``path``, and maps the outcome to an exit code. A
    path that is not a directory, a blank ``env``, or a domain that is not found
    or fails to load ends the run early, with the later stages left
    ``skipped``.

    All three stages run under the environment ``env``: ``PROTEAN_ENV`` is set
    to it for the whole call, and the pytest child gets the same value. The
    caller's ``PROTEAN_ENV`` (or its absence) is restored on every return path.

    Init and check import the domain module in the calling process, so call this
    once per process. When the module is already in ``sys.modules`` (imported by
    the caller or by an earlier call), init and check reuse it with the config it
    loaded then. A different project whose module has the same dotted name gets
    the first project's domain. The tests stage still runs under ``env``.
    """
    # Every stage starts as "skipped", so the envelope carries all three keys
    # after an early failure too.
    stages: dict[str, dict[str, Any]] = {
        stage: {"status": "skipped"} for stage in _STAGES
    }

    # The tests stage passes ``--path`` to ``subprocess.run(cwd=...)``. A missing
    # directory or a file raises ``FileNotFoundError`` or ``NotADirectoryError``
    # there. Under ``--json``, the traceback would corrupt the envelope. The path
    # check runs first, as a usage error, before any init work.
    if not os.path.isdir(path):
        msg = f"--path is not a directory: {path}"
        return _early_result(stages, _EXIT_USAGE, msg)

    # A blank name selects no config overlay, yet on the command line it looks
    # like a choice. Surrounding spaces match no overlay name, so strip() drops
    # them.
    env = env.strip()
    if not env:
        return _early_result(stages, _EXIT_USAGE, "--env must not be blank")

    # ``Domain.__init__`` reads ``PROTEAN_ENV`` when it loads config, and
    # ``derive_domain`` constructs the domain by importing its module, so the
    # variable must be set before init starts.
    previous_env = os.environ.get("PROTEAN_ENV")
    os.environ["PROTEAN_ENV"] = env
    try:
        return _run_stages(stages, domain, path, env)
    finally:
        if previous_env is None:
            os.environ.pop("PROTEAN_ENV", None)
        else:
            os.environ["PROTEAN_ENV"] = previous_env


def _run_stages(
    stages: dict[str, dict[str, Any]], domain: str, path: str, env: str
) -> VerifyResult:
    try:
        with stdout_to_stderr():
            derived_domain = derive_domain(domain)
    except NoDomainException as exc:
        msg = f"Error loading Protean domain: {exc.args[0]}"
        stages["init"] = {"status": "fail", "error": msg}
        # ``locate_domain`` (domain_discovery.py) raises ``NoDomainException``
        # when it cannot find the module. It raises the same exception, with a
        # "While importing ..." prefix, when importing the module raises
        # ``ImportError``. Only the
        # first is a usage error (a bad ``--domain``). The second means the
        # domain was found but failed to load, so it gets the init-failure code.
        exit_code = (
            _EXIT_INIT
            if str(exc.args[0]).startswith("While importing ")
            else _EXIT_USAGE
        )
        return _early_result(stages, exit_code, msg)
    except Exception as exc:  # noqa: BLE001 - CLI boundary: importing user code can raise anything
        # ``derive_domain`` wraps domain-not-found and most import errors in
        # ``NoDomainException``. Any other exception a domain module raises during
        # import, such as a ``SyntaxError`` or an exception from its own top-level
        # code, propagates unchanged. The command exits 3 for it. A domain whose
        # ``.init()`` raises gets the same init-failure code. No unhandled
        # traceback reaches the user.
        msg = f"Domain failed to initialize: {exc}"
        stages["init"] = {"status": "fail", "error": msg}
        return _early_result(stages, _EXIT_INIT, msg)

    # ``derive_domain`` returns ``None`` when the path is empty and
    # ``PROTEAN_DOMAIN`` is unset, as with ``-d ""``, or ``-d "$PROTEAN_DOMAIN"``
    # with the variable unset. It counts as domain-not-found, so the command
    # needs no assert here.
    if derived_domain is None:
        msg = "No domain found. Provide --domain or set PROTEAN_DOMAIN."
        stages["init"] = {"status": "fail", "error": msg}
        return _early_result(stages, _EXIT_USAGE, msg)

    try:
        with stdout_to_stderr():
            derived_domain.init(traverse=True)
    except Exception as exc:  # noqa: BLE001 - CLI boundary: user domain code can raise anything
        msg = f"Domain failed to initialize: {exc}"
        stages["init"] = {"status": "fail", "error": msg}
        return _early_result(stages, _EXIT_INIT, msg)

    stages["init"] = {"status": "pass", "error": None}

    check_failed, stages["check"] = _run_check(derived_domain)

    # Tests run even when check failed, so the envelope carries every stage's
    # result. The exit code below still puts check before tests.
    tests_stage, tests_output = _run_tests(path, env)
    stages["tests"] = tests_stage

    status: EnvelopeStatus = "pass" if _verdict(stages) == "pass" else "fail"

    if check_failed:
        exit_code = _EXIT_CHECK
    elif tests_stage["status"] == "fail":
        exit_code = _EXIT_TESTS
    else:
        exit_code = _EXIT_OK

    return VerifyResult(
        stages=stages,
        exit_code=exit_code,
        status=status,
        tests_output=tests_output,
    )


def _early_result(
    stages: dict[str, dict[str, Any]], code: int, error_line: str
) -> VerifyResult:
    """Build the result of a usage or init failure caught before check and tests run.

    The envelope status follows the exit-code class: ``"error"`` for usage and
    ``"fail"`` for a detected failure. The error line goes to ``data.error`` only
    when no stage carries it, as with the up-front ``--path`` check. It thus
    never appears twice with ``data.stages.init.error``.
    """
    status: EnvelopeStatus = "error" if code == _EXIT_USAGE else "fail"
    envelope_error = error_line if stages["init"]["status"] == "skipped" else ""
    return VerifyResult(
        stages=stages,
        exit_code=code,
        status=status,
        error_line=error_line,
        envelope_error=envelope_error,
    )


def verify(
    ctx: typer.Context,
    domain: Annotated[
        str,
        typer.Option(
            "--domain",
            "-d",
            help="Path to the domain module (e.g. 'my_app.domain')",
        ),
    ] = ".",
    path: Annotated[
        str,
        typer.Option(
            "--path",
            help="Project directory to run the tests in (where pytest is invoked)",
        ),
    ] = ".",
    env: Annotated[
        str,
        typer.Option(
            "--env",
            help="Environment (PROTEAN_ENV) that init, check and tests all run under",
        ),
    ] = "test",
    json_output: Annotated[
        bool,
        typer.Option(
            "--json",
            help="Emit a machine-readable JSON envelope instead of a table",
        ),
    ] = False,
) -> None:
    """Initialize a domain, run check and run its tests, with one verdict."""
    # Logs move to stderr before ``derive_domain`` imports the domain module. An
    # import-time log then cannot corrupt the JSON envelope on stdout. A
    # configuration from --log-config, --log-level or --log-format stays in place.
    from protean.cli._helpers import CTX_LOG_CONFIGURED  # noqa: PLC0415

    parent_obj = ctx.obj or {}
    route_logs_to_stderr(
        log_already_configured=bool(parent_obj.get(CTX_LOG_CONFIGURED))
    )

    result = run_verify(domain, path, env)

    # The red error line goes to stderr, so stdout under ``--json`` stays one
    # parseable object.
    if not json_output and result.error_line:
        _ERR_CONSOLE.print(f"[red]{escape(result.error_line)}[/red]")
    _emit(
        json_output,
        result.stages,
        result.tests_output,
        result.status,
        error=result.envelope_error,
    )
    raise typer.Exit(result.exit_code)


def _validate_lint_level(lint_config: dict[str, Any]) -> str | None:
    """Return an error message if ``[lint].level`` is not a valid floor, else ``None``."""
    level = lint_config.get("level", "warn")
    if not isinstance(level, str) or level not in _LINT_LEVELS:
        return f"[lint].level: {level!r} is invalid. Use 'error', 'warn', or 'info'."
    return None


def _check_gates(counts: dict[str, Any], lint_level: str) -> bool:
    """Return whether a check result gates under ``[lint].level``.

    ``protean check`` uses the same rule.
    """
    if counts["errors"] > 0:
        return True
    if lint_level == "error":
        return False
    if counts["warnings"] > 0:
        return True
    return bool(lint_level == "info" and counts["infos"] > 0)


def _config_error_stage(message: str, code: str) -> dict[str, Any]:
    """Build a check-stage dict that carries one fatal error.

    The error is a bad config or a ``check()`` crash. The dict has the shape of
    a real check result, so the envelope keys and the human renderer stay the
    same.
    """
    return {
        "status": "fail",
        "counts": {"errors": 1, "warnings": 0, "infos": 0},
        "errors": [{"code": code, "message": message}],
        "diagnostics": [],
    }


def _run_check(domain: Any) -> tuple[bool, dict[str, Any]]:
    """Validate the ``[lint]`` config, run ``Domain.check`` and decide if check gates.

    ``Domain.check()`` does not validate ``[lint].level``. It reports a malformed
    ``[lint]`` value only by raising ``ConfigurationError``. This function first
    runs the validation ``protean check`` runs. Every bad ``[lint]`` value (a
    non-table ``[lint]``, an invalid ``level``, a bad ``suppressions`` count)
    then becomes an ``INVALID_LINT_CONFIG`` check-stage error (exit 4).

    Returns:
        ``(check_failed, stage_dict)``.
    """
    # The local import keeps ``protean --help`` from loading the IR builder, as
    # in ``check.py``.
    from protean.ir.builder import (  # noqa: PLC0415
        validate_lint_suppressions,
        validate_lint_table,
    )

    lint_config = domain.config.get("lint", {})
    # The table check runs first, because reading ``level`` or ``suppressions``
    # off a non-table ``[lint]`` would raise.
    config_error = validate_lint_table(lint_config) or _validate_lint_level(lint_config)
    if config_error is None:
        config_error = validate_lint_suppressions(lint_config.get("suppressions", {}))
    if config_error is not None:
        return True, _config_error_stage(config_error, "INVALID_LINT_CONFIG")

    try:
        with stdout_to_stderr():
            result = domain.check()
    except Exception as exc:  # noqa: BLE001 - CLI boundary: a crash must exit 4, not dump a traceback
        # ``check()`` re-runs the steps of ``_prepare()`` without validation and
        # builds the IR, and neither is wrapped here. No trigger is known, because
        # init already succeeded. A crash must still exit 4, as the exit codes in
        # the module docstring state.
        return True, _config_error_stage(f"Domain check failed: {exc}", "CHECK_FAILED")

    lint_level = lint_config.get("level", "warn")
    check_failed = _check_gates(result["counts"], lint_level)
    stage = {
        "status": "fail" if check_failed else "pass",
        "counts": result["counts"],
        "errors": result["errors"],
        "diagnostics": result["diagnostics"],
    }
    return check_failed, stage


def _parse_counts(stdout: str) -> tuple[int, int]:
    """Return the ``(passed, failed)`` counts from pytest's final summary line.

    A count missing from the summary is 0, and output with no summary line at
    all gives ``(0, 0)``.
    """
    for line in reversed(stdout.splitlines()):
        match = _SUMMARY_RE.match(_ANSI_RE.sub("", line).strip())
        if match is None:
            continue
        body = match.group("body")
        passed_match = _PASSED_RE.search(body)
        failed_match = _FAILED_RE.search(body)
        return (
            int(passed_match.group(1)) if passed_match else 0,
            int(failed_match.group(1)) if failed_match else 0,
        )
    return 0, 0


def _run_tests(path: str, env: str) -> tuple[dict[str, Any], str]:
    """Run the project's pytest suite in ``path`` under ``env``.

    Returns:
        The stage result for the envelope, and the raw pytest output. The output
        stays out of the envelope, and only the human table uses it.
    """
    child_env = dict(os.environ)
    # The child environment matches the one the scaffold-test harness builds.
    # Dropping VIRTUAL_ENV stops a leaked value from pointing the child at a
    # source tree other than the one of ``sys.executable``. Dropping
    # PROTEAN_DEBUG keeps a value exported in the parent shell out of the
    # project's own test run. PROTEAN_ENV is the environment verify chose for all
    # stages.
    for var in ("VIRTUAL_ENV", "PROTEAN_DEBUG"):
        child_env.pop(var, None)
    child_env["PROTEAN_ENV"] = env
    # Right after ``protean new``, a src-layout project is usually not installed.
    # Its tests then need ``src`` on the path to import the package. The
    # prepended path does no harm to an installed project.
    src = os.path.join(path, "src")
    if os.path.isdir(src):
        existing = child_env.get("PYTHONPATH", "")
        child_env["PYTHONPATH"] = src + os.pathsep + existing if existing else src

    # ``--verbosity`` sets the level outright, where ``-q`` only lowers it: a
    # project with ``addopts = -q`` plus a forced ``-q`` runs at -2, and pytest
    # prints no summary line at that level.
    # The ``pinned_env`` plugin makes ``env`` win over a ``--protean-env`` in the
    # project's pytest options. Passing ``--protean-env`` here instead fails in a
    # project that turns the Protean pytest plugin off. An environment variable
    # would reach every pytest run that the project's tests start.
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--verbosity=-1",
            "-p",
            "protean.integrations.pytest.pinned_env",
        ],
        cwd=path,
        capture_output=True,
        text=True,
        # Under a non-UTF-8 locale, strict decoding of pytest output with
        # non-decodable bytes raises ``UnicodeDecodeError`` here.
        errors="replace",
        env=child_env,
        check=False,
    )
    output = completed.stdout + completed.stderr
    returncode = completed.returncode

    # pytest writes its summary to stdout. The code builds ``output`` as stdout
    # followed by stderr.
    # Parsing stdout alone keeps a trailing stderr line from passing as the
    # summary.
    passed, failed = _parse_counts(completed.stdout)

    # A missed count parse never changes the status.
    status = "pass" if returncode in (_EXIT_OK, _PYTEST_NO_TESTS) else "fail"

    return (
        {
            "status": status,
            "returncode": returncode,
            "passed": passed,
            "failed": failed,
        },
        output,
    )


def _verdict(stages: dict[str, dict[str, Any]]) -> str:
    return "pass" if all(stages[s]["status"] == "pass" for s in _STAGES) else "fail"


def _envelope(
    stages: dict[str, dict[str, Any]], status: EnvelopeStatus, error: str = ""
) -> dict[str, Any]:
    """Build the shared CLI envelope from the stage results.

    The verdict and per-stage tree go under ``data``. The check-stage
    diagnostics go at the top level, empty when check never ran. ``status`` is
    the coarse verdict: ``"pass"`` when all stages pass, ``"fail"`` for a stage
    the command detected as failing, and ``"error"`` for a usage error it could
    not run past. ``error`` is set only for a usage error caught before any stage
    ran. It goes to ``data.error``, as in the usage-error shape of ``check``. The
    message then stays in ``--json`` output when no stage carries it.
    """
    diagnostics = stages["check"].get("diagnostics", [])
    data: dict[str, Any] = {"verdict": _verdict(stages), "stages": stages}
    if error:
        data["error"] = error
    return build_envelope(status=status, data=data, diagnostics=diagnostics)


def _emit(
    json_output: bool,
    stages: dict[str, dict[str, Any]],
    tests_output: str,
    status: EnvelopeStatus,
    error: str = "",
) -> None:
    if json_output:
        envelope = _envelope(stages, status, error=error)
        typer.echo(json.dumps(envelope, indent=2, sort_keys=True))
    else:
        _render(stages, tests_output)


def _render(stages: dict[str, dict[str, Any]], tests_output: str) -> None:
    """Print a per-stage table and an overall verdict line."""
    label = {
        "pass": "[bold green]PASS[/bold green]",
        "fail": "[bold red]FAIL[/bold red]",
        "skipped": "[dim]SKIPPED[/dim]",
    }
    print("\n  Protean verify")
    for stage in _STAGES:
        status = stages[stage]["status"]
        detail = _stage_detail(stage, stages[stage])
        print(f"    {stage:<7} {label.get(status, status)}{detail}")

    # The check diagnostics and the tail of the pytest output show why a stage
    # failed.
    _render_check_detail(stages["check"])
    if stages["tests"]["status"] == "fail":
        _render_pytest_tail(tests_output)

    verdict = _verdict(stages)
    overall = label.get("pass" if verdict == "pass" else "fail")
    print(f"\n  Overall: {overall}\n")


def _stage_detail(stage: str, data: dict[str, Any]) -> str:
    """Return the one-line summary for a stage's row."""
    if stage == "check" and "counts" in data:
        counts = data["counts"]
        return (
            f"  ({counts['errors']} error(s), {counts['warnings']} warning(s), "
            f"{counts['infos']} info(s))"
        )
    if stage == "tests" and "returncode" in data:
        if data["returncode"] == _PYTEST_NO_TESTS:
            return "  (no tests collected)"
        return f"  ({data['passed']} passed, {data['failed']} failed)"
    if stage == "init" and data.get("error"):
        first_line = data["error"].strip().splitlines()[0]
        return f"  ({escape(first_line)})"
    return ""


def _render_pytest_tail(tests_output: str) -> None:
    """Print the last lines of the pytest output, which show why the tests stage failed.

    ``verify``'s human table and ``protean new --from-model`` both call it, so a
    failed build shows the pytest tail in both.
    """
    if not tests_output.strip():
        return
    print("\n  [bold]pytest output:[/bold]")
    for line in tests_output.strip().splitlines()[-15:]:
        print(f"    {line}")


def _render_check_detail(check: dict[str, Any]) -> None:
    """Print the check errors and diagnostics, which explain a check failure.

    Messages are arbitrary text (a config error naming ``[lint].suppressions``,
    a rule message with a class name in brackets). Each is escaped before the
    ``rich`` print, because ``rich`` parses a bracketed token such as ``[lint]``
    as markup and drops it from the output.
    """
    for err in check.get("errors", []):
        print(f"    [red]✗ {escape(err['message'])}[/red]")
    for diag in check.get("diagnostics", []):
        level = diag.get("level", "info")
        marker = {"error": "[red]✗[/red]", "warning": "[yellow]![/yellow]"}.get(
            level, "[cyan]·[/cyan]"
        )
        code = diag.get("code", "")
        prefix = f"[dim]{escape(code)}:[/dim] " if code else ""
        print(f"    {marker} {prefix}{escape(diag['message'])}")
