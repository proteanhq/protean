"""CLI command that validates a domain and reports its findings."""

import importlib.util
import json
import logging
import os
from typing import TYPE_CHECKING, Annotated, Any, NoReturn

import typer
from rich import print
from rich.markup import escape

import protean
from protean.cli._helpers import CTX_LOG_CONFIGURED, handle_cli_exceptions
from protean.cli.result import (
    EXIT_FAILURE,
    build_envelope,
    describe_exception,
    emit_usage_error,
    route_logs_to_stderr,
    stdout_to_stderr,
)
from protean.exceptions import NoDomainException
from protean.utils.domain_discovery import derive_domain

if TYPE_CHECKING:
    from protean.domain import Domain

logger = logging.getLogger(__name__)

# An unknown ``--format`` is a usage error (exit 2). It never falls through to
# the rich renderer.
_FORMATS = frozenset({"rich", "json", "sarif", "github-annotations"})

# A lower number is more severe. The ``--level`` filter compares against it.
_LEVEL_ORDER = {"error": 0, "warning": 1, "info": 2}

# ``[lint].level`` sets the lowest severity that fails the run.
_LINT_LEVELS = frozenset({"error", "warn", "info"})

# SARIF 2.1.0 has no ``info`` level, so an info finding becomes ``note``. Call
# sites use ``.get(level, "note")``, so an unexpected level maps to ``note``
# and never raises.
_SARIF_LEVEL = {"error": "error", "warning": "warning", "info": "note"}

# GitHub Actions has no ``info`` workflow command, so an info finding becomes
# ``notice``. Call sites use ``.get(level, "notice")``.
_GHA_LEVEL = {"error": "error", "warning": "warning", "info": "notice"}

# Pinned SARIF 2.1.0 schema URI (top-level ``$schema``).
_SARIF_SCHEMA = (
    "https://raw.githubusercontent.com/oasis-tcs/sarif-spec/master/"
    "Schemata/sarif-schema-2.1.0.json"
)


@handle_cli_exceptions("check")
def check(
    ctx: typer.Context,
    domain: Annotated[
        str,
        typer.Option(
            "--domain",
            "-d",
            help="Path to the domain module (e.g. 'my_app.domain')",
        ),
    ] = ".",
    format: Annotated[
        str,
        typer.Option(
            "--format",
            "-f",
            help="Output format: 'rich' (default), 'json', 'sarif', or 'github-annotations'",
        ),
    ] = "rich",
    level: Annotated[
        str,
        typer.Option(
            "--level",
            "-l",
            help="Minimum severity to show: 'error', 'warning', or 'info' (default)",
        ),
    ] = "info",
    quiet: Annotated[
        bool,
        typer.Option(
            "--quiet",
            "-q",
            help="Quiet mode: show only counts and exit code",
        ),
    ] = False,
) -> None:
    """Validate a Protean domain and report errors, warnings, and diagnostics."""
    # Logs go to stderr before ``derive_domain`` imports the domain module. An
    # import-time log on stdout would break the machine payload. A logging setup
    # from the root ``--log-config``, ``--log-level`` or ``--log-format`` flag
    # stays in place.
    parent_obj = ctx.obj or {}
    route_logs_to_stderr(
        log_already_configured=bool(parent_obj.get(CTX_LOG_CONFIGURED))
    )

    if format not in _FORMATS:
        _fail_usage(
            format,
            f"Invalid --format: {format!r}. Use 'rich', 'json', 'sarif', "
            "or 'github-annotations'.",
        )
    if level not in _LEVEL_ORDER:
        _fail_usage(
            format,
            f"Invalid --level: {level!r}. Use 'error', 'warning', or 'info'.",
        )

    try:
        with stdout_to_stderr():
            derived_domain = derive_domain(domain)
    except NoDomainException as exc:
        msg = f"Error loading Protean domain: {exc.args[0]}"
        _fail_usage(format, msg)
    except Exception as exc:  # noqa: BLE001 - CLI boundary: importing user code can raise anything
        # At import, discovery converts only ImportError to NoDomainException.
        # Any other error at import, such as a SyntaxError or a RuntimeError,
        # also means the domain did not load.
        _fail_usage(format, f"Error loading Protean domain: {describe_exception(exc)}")

    assert derived_domain is not None

    lint_level = _lint_level(derived_domain, format)

    try:
        with stdout_to_stderr():
            result = derived_domain.check()
    # Traversal imports every sibling module of the domain file, and any of them
    # can raise. Report it as one line, never a traceback.
    except Exception as exc:  # noqa: BLE001 - CLI boundary: check runs user code
        _fail_usage(
            format, f"Error checking domain '{domain}': {describe_exception(exc)}"
        )

    # The exit code and every machine format use the unfiltered result.
    # ``--level`` filters only the human rich and quiet views. A machine
    # consumer (the JSON envelope, SARIF or the annotations) gets every finding
    # and can filter for itself. A ``status="fail"`` envelope then always
    # carries the diagnostics and counts that caused it.
    gates = _gates(result["counts"], lint_level)

    _emit_result(result, derived_domain, format, level, gates, quiet)

    # Every findings failure exits 1, and the envelope carries the severity.
    # Usage and IO errors exit 2 on the paths above.
    if gates:
        raise typer.Exit(code=EXIT_FAILURE)


def _lint_level(derived_domain: "Domain", format: str) -> str:
    """Validate the ``[lint]`` config table and return its ``level``.

    Exits 2 through :func:`_fail_usage` when the table, the level or the
    suppressions are invalid.
    """
    # The local import keeps ``protean --help`` from loading the IR builder.
    from protean.ir.builder import (  # noqa: PLC0415
        validate_lint_suppressions,
        validate_lint_table,
    )

    lint_config = derived_domain.config.get("lint", {})
    lint_table_error = validate_lint_table(lint_config)
    if lint_table_error:
        _fail_usage(format, f"Invalid config: {lint_table_error}")

    # The table is validated up front, like ``--level``, so a typo fails at once
    # with a clear message.
    lint_level = lint_config.get("level", "warn")
    if not isinstance(lint_level, str) or lint_level not in _LINT_LEVELS:
        _fail_usage(
            format,
            f"Invalid [lint].level: {lint_level!r}. Use 'error', 'warn', or 'info'.",
        )

    # The IR builder reads ``[lint].suppressions``. Without this check, a config
    # typo would surface as the builder's ``ConfigurationError`` traceback.
    suppressions_error = validate_lint_suppressions(lint_config.get("suppressions", {}))
    if suppressions_error:
        _fail_usage(format, f"Invalid config: {suppressions_error}")
    return lint_level


def _emit_result(
    result: dict[str, Any],
    derived_domain: "Domain",
    format: str,
    level: str,
    gates: bool,
    quiet: bool,
) -> None:
    """Write the check result to stdout in the requested format."""
    if format == "json":
        # The envelope holds the full, unfiltered diagnostics at the top level.
        # Its status matches the exit code: ``pass`` at 0, ``fail`` at 1.
        envelope = build_envelope(
            status="fail" if gates else "pass",
            data={k: result[k] for k in ("domain", "status", "counts", "errors")},
            diagnostics=result["diagnostics"],
        )
        typer.echo(json.dumps(envelope, indent=2, sort_keys=True))
    elif format == "sarif":
        typer.echo(
            json.dumps(
                _format_sarif(result, derived_domain),
                indent=2,
                sort_keys=True,
            )
        )
    elif format == "github-annotations":
        typer.echo(_format_github_annotations(result, derived_domain))
    else:
        _filter_for_display(result, level, gates)
        if quiet:
            _print_quiet(result)
        else:
            _print_rich(result)


def _filter_for_display(result: dict[str, Any], level: str, gates: bool) -> None:
    """Apply the ``--level`` severity threshold to ``result`` in place.

    Drops diagnostics below ``level`` and recomputes the warning and info counts
    and the status to match. Use it only for the rich and quiet views. When
    ``gates`` is true and no findings remain, the status is ``"fail"``.
    """
    threshold = _LEVEL_ORDER[level]
    result["diagnostics"] = [
        d
        for d in result["diagnostics"]
        if _LEVEL_ORDER.get(d.get("level"), 2) <= threshold
    ]
    result["counts"]["warnings"] = sum(
        1 for d in result["diagnostics"] if d.get("level") == "warning"
    )
    result["counts"]["infos"] = sum(
        1 for d in result["diagnostics"] if d.get("level") == "info"
    )
    if result["counts"]["errors"] > 0:
        result["status"] = "fail"
    elif result["counts"]["warnings"] > 0:
        result["status"] = "warn"
    elif result["counts"]["infos"] > 0:
        result["status"] = "info"
    elif gates:
        # --level hid the findings that fail the run, and the process still
        # exits non-zero, so "pass" would contradict the exit code.
        result["status"] = "fail"
    else:
        result["status"] = "pass"


def _gates(counts: dict[str, int], lint_level: str) -> bool:
    """Return whether the unfiltered counts fail the run at ``lint_level``."""
    if counts["errors"] > 0:
        return True
    if lint_level == "error":
        return False
    if counts["warnings"] > 0:
        return True
    return bool(lint_level == "info" and counts["infos"] > 0)


def _fail_usage(fmt: str, message: str) -> NoReturn:
    """Report a usage or environment error and exit with clean stdout.

    Under ``--format json`` the envelope carries the error. Every other format
    prints a red line to stderr.
    """
    emit_usage_error(as_json=(fmt == "json"), message=message)


def _print_quiet(result: dict[str, Any]) -> None:
    """Print counts-only output for CI scripts."""
    counts = result["counts"]
    status = result["status"]
    domain_name = result["domain"]
    print(
        f"{domain_name}: {status} (errors={counts['errors']}, warnings={counts['warnings']}, infos={counts['infos']})"
    )


def _print_rich(result: dict[str, Any]) -> None:
    """Print a rich-formatted check report to the terminal."""
    domain_name = escape(result["domain"])
    status = result["status"]
    counts = result["counts"]

    status_style = {
        "pass": "[bold green]PASS[/bold green]",
        "info": "[bold cyan]INFO[/bold cyan]",
        "warn": "[bold yellow]WARN[/bold yellow]",
        "fail": "[bold red]FAIL[/bold red]",
    }
    print(f"\n  Domain: [bold]{domain_name}[/bold]  {status_style.get(status, status)}")

    _print_counts(counts)

    error_diagnostics = [d for d in result["diagnostics"] if d.get("level") == "error"]
    if result["errors"] or error_diagnostics:
        print(f"\n  [bold red]Errors ({counts['errors']}):[/bold red]")
        for err in result["errors"]:
            print(f"    [red]✗[/red] {escape(err['message'])}")
        _print_diagnostics(error_diagnostics, "[red]✗[/red]")

    warnings = [d for d in result["diagnostics"] if d.get("level") == "warning"]
    infos = [d for d in result["diagnostics"] if d.get("level") == "info"]

    if warnings:
        print(f"\n  [bold yellow]Warnings ({len(warnings)}):[/bold yellow]")
        _print_diagnostics(warnings, "[yellow]![/yellow]")

    if infos:
        print(f"\n  [bold cyan]Info ({len(infos)}):[/bold cyan]")
        _print_diagnostics(infos, "[cyan]·[/cyan]")

    if status == "pass":
        print("\n  [green]All checks passed.[/green]")
    elif status == "info":
        print("\n  [cyan]All checks passed with informational findings.[/cyan]")
    elif status == "fail" and not counts["errors"] and not warnings and not infos:
        # ``--level`` hid every finding that made [lint].level gate the run.
        print(
            "\n  [red]Failing findings are hidden by --level; rerun with a "
            "lower --level to see them.[/red]"
        )

    print()


def _print_counts(counts: dict[str, int]) -> None:
    """Print the non-zero error, warning and info counts on one line."""
    parts = []
    if counts["errors"]:
        parts.append(f"[red]{counts['errors']} error(s)[/red]")
    if counts["warnings"]:
        parts.append(f"[yellow]{counts['warnings']} warning(s)[/yellow]")
    if counts["infos"]:
        parts.append(f"[cyan]{counts['infos']} info(s)[/cyan]")
    if parts:
        print(f"  {', '.join(parts)}")


def _print_diagnostics(diagnostics: list[dict[str, Any]], marker: str) -> None:
    """Print each diagnostic as one line: *marker*, the code if any, the message."""
    for diag in diagnostics:
        code = diag.get("code", "")
        prefix = f"[dim]{escape(code)}:[/dim] " if code else ""
        print(f"    {marker} {prefix}{escape(diag['message'])}")


def _element_module_map(domain: Any) -> dict[str, str]:
    """Map each registered element's FQN to its defining module.

    A rule diagnostic names its ``element`` by FQN, and the registry keys
    elements by the same FQN. The walk skips ``internal`` records, as the IR
    builder does. SARIF and annotation output use the map to find the source
    file of a diagnostic's element.
    """
    from protean.utils import fqn  # noqa: PLC0415

    module_map: dict[str, str] = {}
    for records in domain._domain_registry._elements.values():
        for record in records.values():
            if getattr(record, "internal", False):
                continue
            module_map[fqn(record.cls)] = record.cls.__module__
    return module_map


def _workspace_relative_uri(origin: str) -> str:
    """Return the module file ``origin`` as a POSIX path relative to the workspace root.

    GitHub Code Scanning resolves a SARIF ``artifactLocation.uri`` against the
    workspace root (``GITHUB_WORKSPACE``). GitHub Actions resolves an
    annotation's ``file=`` the same way. An absolute path matches no file in the
    checked-out PR, so GitHub drops the finding. The base is
    ``GITHUB_WORKSPACE`` when it is set. A workflow step can then change into a
    subdirectory before ``protean check`` and still get paths from the repo
    root.
    Without the variable, the base is the current directory. The path uses
    ``/`` separators, as the SARIF spec requires. The function returns the
    absolute path only when no relative path exists, such as on a different
    Windows drive.
    """
    base = os.environ.get("GITHUB_WORKSPACE") or None
    try:
        rel = os.path.relpath(origin, start=base)
    except ValueError:
        return origin
    return rel.replace(os.sep, "/")


def _resolve_sarif_location(
    element_fqn: str, module_map: dict[str, str]
) -> dict[str, Any] | None:
    """Return the SARIF ``location`` dict for an element FQN, or ``None``.

    ``None`` gives a run-level result with no location, which is valid SARIF.
    The function returns ``None`` when the FQN is not a registered public
    element, as for validator errors and domain-scoped diagnostics. It also
    returns ``None`` when the module does not resolve to a file. It never
    raises. The path is relative to the workspace, so it maps to the PR diff on
    GitHub.
    """
    module = module_map.get(element_fqn)
    if not module:
        return None
    try:
        spec = importlib.util.find_spec(module)
        origin = spec.origin if spec else None
    # ``find_spec`` can import a parent package that is not loaded yet. That
    # import runs the package's ``__init__``, which can raise anything. The report then drops the
    # location and still renders.
    except Exception as exc:  # noqa: BLE001 - find_spec runs user package code
        logger.debug("Cannot locate module %s: %r", module, exc)
        return None
    if not origin:
        return None
    return {
        "physicalLocation": {
            "artifactLocation": {"uri": _workspace_relative_uri(origin)}
        }
    }


def _format_sarif(result: dict[str, Any], domain: Any) -> dict[str, Any]:
    """Render a check result as a SARIF 2.1.0 document.

    A run has either ``errors`` or ``diagnostics``. The two lists have
    different shapes. Each validator error or IR-build error becomes an
    ``error`` result with no location and no rule metadata. Each rule
    diagnostic carries its rule metadata and a location found by its element
    FQN when one resolves. The function keeps one ``reportingDescriptor``
    per code across both lists, the first it meets.
    """
    module_map = _element_module_map(domain)
    rules: dict[str, dict[str, Any]] = {}
    sarif_results: list[dict[str, Any]] = []

    def _descriptor(
        code: str,
        message: str,
        rule: dict[str, Any] | None,
        suggestion: str | None,
    ) -> None:
        if code in rules:
            return
        fix = (rule or {}).get("fix", "")
        help_text = fix
        if suggestion and suggestion != fix:
            help_text = f"{fix}\n{suggestion}".strip()
        rules[code] = {
            "id": code,
            "shortDescription": {"text": message or code},
            "fullDescription": {"text": (rule or {}).get("rationale", "")},
            "help": {"text": help_text},
            "helpUri": (
                "https://docs.proteanhq.com/reference/fitness-functions#"
                f"{code.lower().replace('_', '-')}"
            ),
        }

    for err in result.get("errors", []):
        code = err["code"]
        _descriptor(code, err.get("message", code), None, None)
        sarif_results.append(
            {
                "ruleId": code,
                "level": "error",
                "message": {"text": err["message"]},
                "locations": [],
            }
        )

    for diag in result.get("diagnostics", []):
        code = diag["code"]
        _descriptor(
            code, diag.get("message", code), diag.get("rule"), diag.get("suggestion")
        )
        loc = _resolve_sarif_location(diag.get("element", ""), module_map)
        sarif_results.append(
            {
                "ruleId": code,
                "level": _SARIF_LEVEL.get(diag.get("level"), "note"),
                "message": {"text": diag["message"]},
                "locations": [loc] if loc else [],
            }
        )

    return {
        "version": "2.1.0",
        "$schema": _SARIF_SCHEMA,
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "protean",
                        "version": protean.__version__,
                        "informationUri": "https://docs.proteanhq.com/reference/cli/check",
                        "rules": list(rules.values()),
                    }
                },
                "results": sarif_results,
            }
        ],
    }


def _escape_annotation(text: str) -> str:
    r"""Escape a GitHub Actions annotation message body.

    ``%`` is escaped first, so the ``%`` in the ``\r`` and ``\n`` escapes is
    not escaped a second time.
    """
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _escape_property(value: str) -> str:
    r"""Escape a GitHub Actions annotation property value, such as ``file=``.

    GitHub separates properties with ``,`` and starts the message with ``::``.
    The function therefore also escapes ``:`` and ``,`` in a property value.
    GitHub's ``@actions/core`` toolkit does the same. Without these escapes,
    GitHub misreads a path with a comma (``src/orders,v2/model.py``) or a
    Windows drive colon (``C:\proj\model.py``), and the annotation breaks.
    """
    return _escape_annotation(value).replace(":", "%3A").replace(",", "%2C")


def _format_github_annotations(result: dict[str, Any], domain: Any) -> str:
    """Render a check result as GitHub Actions workflow-command annotations.

    Each finding becomes one ``::error``, ``::warning`` or ``::notice`` command.
    A validator error has no FQN, so its ``::error`` has no ``file=``. A rule
    diagnostic carries ``file=<path>`` when its element resolves to a file.
    """
    module_map = _element_module_map(domain)
    lines: list[str] = []

    for err in result.get("errors", []):
        msg = _escape_annotation(f"RULE [{err['code']}] {err['message']}")
        lines.append(f"::error::{msg}")

    for diag in result.get("diagnostics", []):
        gha = _GHA_LEVEL.get(diag.get("level"), "notice")
        loc = _resolve_sarif_location(diag.get("element", ""), module_map)
        file_param = ""
        if loc:
            path = loc["physicalLocation"]["artifactLocation"]["uri"]
            file_param = f" file={_escape_property(path)}"
        msg = _escape_annotation(f"RULE [{diag['code']}] {diag['message']}")
        lines.append(f"::{gha}{file_param}::{msg}")

    return "\n".join(lines)
