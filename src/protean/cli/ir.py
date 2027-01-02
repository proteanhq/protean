"""The ``protean ir`` commands, which show, compare and check the domain's IR."""

import json
from dataclasses import asdict
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, NoReturn

import typer
from rich import get_console, print
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from protean.cli._helpers import visible_deprecations
from protean.cli._ir_utils import load_domain_ir, load_ir_file
from protean.cli.result import EXIT_FAILURE, EXIT_OK, emit_usage_error, stdout_to_stderr
from protean.exceptions import ConfigurationError, NoDomainException
from protean.ir.config import CompatConfig, load_config
from protean.ir.constants import canonical_ir_json
from protean.ir.diff import (
    CompatibilityReport,
    breaking_change_messages,
    classify_changes,
    diff_ir,
)
from protean.ir.generators.event_model import generate_event_model_diff
from protean.ir.git import GitError
from protean.ir.staleness import (
    StalenessResult,
    StalenessStatus,
    check_staleness,
    load_stored_ir,
)

app = typer.Typer(no_args_is_help=True)

# ``ir diff``'s command-specific exit class: the diff found only non-breaking
# changes. ``0``-``2`` follow the CLI-wide convention in ``protean.cli.result``.
EXIT_DIFF_NON_BREAKING = 3


@app.callback()
def callback() -> None:
    """Inspect the domain's Intermediate Representation (IR)."""


@app.command()
def show(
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
            help="Output format: 'json' (default) or 'summary'",
        ),
    ] = "json",
    canonical: Annotated[
        bool,
        typer.Option(
            "--canonical",
            help=(
                "Omit the volatile 'generated_at' timestamp for a stable "
                "baseline (json format only). Ideal for committed "
                ".protean/ir.json snapshots."
            ),
        ),
    ] = False,
) -> None:
    """Show the domain's IR."""
    if format not in ("json", "summary"):
        print(
            f"[red]Error:[/red] invalid --format: {format!r}. "
            "Choose from: json, summary"
        )
        raise typer.Abort()

    ir = load_domain_ir(domain)

    if format == "summary":
        _print_summary(ir)
    elif canonical:
        typer.echo(canonical_ir_json(ir))
    else:
        typer.echo(json.dumps(ir, indent=2, sort_keys=True))


@app.command()
def diff(
    left: Annotated[
        str,
        typer.Option(
            "--left",
            "-l",
            help="Path to the left (baseline) IR JSON file",
        ),
    ] = "",
    right: Annotated[
        str,
        typer.Option(
            "--right",
            "-r",
            help="Path to the right (current) IR JSON file",
        ),
    ] = "",
    domain: Annotated[
        str,
        typer.Option(
            "--domain",
            "-d",
            help=(
                "Domain module path. With --base or alone: live domain is the "
                "'current' (right) side. With --right: live domain is the "
                "'baseline' (left) side."
            ),
        ),
    ] = "",
    base: Annotated[
        str,
        typer.Option(
            "--base",
            "-b",
            help=(
                "Git commit/branch/tag to load the baseline .protean/ir.json from "
                "(e.g. HEAD, main, v0.15.0). Requires --domain."
            ),
        ),
    ] = "",
    dir: Annotated[
        str,
        typer.Option(
            "--dir",
            help="Path to the .protean/ directory (default: .protean)",
        ),
    ] = ".protean",
    format: Annotated[
        str,
        typer.Option(
            "--format",
            "-f",
            help="Output format: 'text' (default), 'json', or 'event-model'",
        ),
    ] = "text",
    current_version: Annotated[
        str,
        typer.Option(
            "--current-version",
            help=(
                "The version you are releasing (e.g. 2.3). Removing a deprecated "
                "element or field is safe once this version reaches its "
                "'removal' version, unless the removal causes another breaking "
                "change. Without it, 'deprecated' does not make the removal "
                "safe. Only numeric segments are compared, so leave out a 'v' "
                "prefix."
            ),
        ),
    ] = "",
) -> None:
    """Compare two IR snapshots and show the differences.

    Modes of operation:
    1. Explicit files:  --left baseline.json --right current.json
    2. Domain vs file:  --domain my_app --right current.json
    3. Auto-baseline:   --domain my_app  (loads .protean/ir.json as baseline)
    4. Git baseline:    --domain my_app --base HEAD

    Exit codes:
      0: no changes detected, or breaking changes under strictness=warn,
         or compatibility checking disabled (strictness=off)
      1: breaking changes found
      2: usage, load or config error (message on stderr, no diff printed)
      3: non-breaking changes only
    """
    _validate_diff_args(left, right, domain, base, format)
    config = _load_compat_config(dir)
    baseline_ir, current_ir = _load_diff_irs(left, right, domain, base, dir)

    # Both sides load even when checking is off, so an input that cannot be
    # found or parsed still exits 2. The comparison does not run, so an IR
    # whose content only the comparison rejects passes under off.
    if config.strictness == "off":
        print("[dim]Compatibility checking is disabled (strictness=off).[/dim]")
        raise typer.Exit(code=EXIT_OK)

    result, report = _compare(baseline_ir, current_ir, current_version.strip() or None)
    _drop_excluded(report, config)
    _echo_diff(format, result, report, baseline_ir, current_ir)
    _exit_for_diff(result, report, config)


def _validate_diff_args(
    left: str, right: str, domain: str, base: str, format: str
) -> None:
    """Exit 2 with a message when the ``ir diff`` options do not form a valid mode.

    Runs before any config or IR is read.
    """
    if format not in ("text", "json", "event-model"):
        emit_usage_error(
            as_json=False,
            message=(
                f"Error: invalid --format: {format!r}. "
                "Choose from: text, json, event-model"
            ),
        )

    if base and not domain:
        emit_usage_error(as_json=False, message="Error: --base requires --domain")

    if base and (left or right):
        emit_usage_error(
            as_json=False,
            message="Error: --base cannot be combined with --left/--right",
        )

    if left and domain:
        emit_usage_error(
            as_json=False, message="Error: --left and --domain are mutually exclusive"
        )

    if left and not right:
        emit_usage_error(
            as_json=False, message="Error: --right is required when using --left"
        )

    if not left and not domain:
        emit_usage_error(
            as_json=False, message="Error: provide either --left or --domain"
        )


def _load_compat_config(protean_dir: str) -> CompatConfig:
    """Load ``config.toml`` from ``protean_dir``, or exit 2 if it is invalid."""
    try:
        with visible_deprecations():
            return load_config(protean_dir)
    # OSError: before Python 3.14, the existence check raises PermissionError
    # when the directory is not searchable.
    except (ValueError, OSError) as exc:
        emit_usage_error(
            as_json=False, message=f"Error: Invalid .protean/config.toml: {exc}"
        )


def _load_diff_irs(
    left: str, right: str, domain: str, base: str, protean_dir: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Load the baseline and current IR for the mode the options select."""
    if base:
        baseline_ir = _load_ir_from_git(base, protean_dir)
        current_ir = load_domain_ir(domain, usage_exit=True)
    elif domain and not right:
        baseline_ir = _load_auto_baseline(protean_dir)
        current_ir = load_domain_ir(domain, usage_exit=True)
    elif domain and right:
        baseline_ir = load_domain_ir(domain, usage_exit=True)
        current_ir = load_ir_file(right, usage_exit=True)
    else:
        baseline_ir = load_ir_file(left, usage_exit=True)
        current_ir = load_ir_file(right, usage_exit=True)
    return baseline_ir, current_ir


def _drop_excluded(report: CompatibilityReport, config: CompatConfig) -> None:
    if config.exclude:
        report.breaking_changes = [
            c for c in report.breaking_changes if not config.is_excluded(c.element_fqn)
        ]
        report.safe_changes = [
            c for c in report.safe_changes if not config.is_excluded(c.element_fqn)
        ]
        report.avro_type_changes = [
            c for c in report.avro_type_changes if not config.is_excluded(c.element_fqn)
        ]


def _echo_diff(
    format: str,
    result: dict[str, Any],
    report: CompatibilityReport,
    baseline_ir: dict[str, Any],
    current_ir: dict[str, Any],
) -> None:
    """Write the diff to stdout in the requested format."""
    if format == "json":
        result["compatibility"] = _compatibility_block(report)
        typer.echo(json.dumps(result, indent=2, sort_keys=True))
    elif format == "event-model":
        # Every loader mode sets both IRs. The renderer checks each change
        # against the IR it comes from.
        typer.echo(_render_event_model(result, baseline_ir, current_ir))
    else:
        typer.echo(_render_text(result, report), nl=False)


def _nothing_to_report(
    result: dict[str, Any], report: CompatibilityReport | None
) -> bool:
    """Return whether the diff, the contracts and the report are all empty.

    Two equal entries can still differ in meaning, when an older schema version
    records one of them. The raw diff is then empty and the report is not.
    """
    summary = result.get("summary", {})
    if summary.get("has_changes", False) or summary.get("has_breaking_changes", False):
        return False
    return report is None or not (report.breaking_changes or report.safe_changes)


def _exit_for_diff(
    result: dict[str, Any], report: CompatibilityReport, config: CompatConfig
) -> NoReturn:
    """Exit with the CI exit code the diff and the strictness setting call for."""
    summary = result.get("summary", {})
    if _nothing_to_report(result, report):
        raise typer.Exit(code=EXIT_OK)
    elif report.is_breaking:
        if config.strictness == "warn":
            print(
                "[yellow]Warning:[/yellow] Breaking changes detected "
                "(strictness=warn, not blocking)."
            )
            raise typer.Exit(code=EXIT_OK)
        raise typer.Exit(code=EXIT_FAILURE)
    elif summary.get("has_breaking_changes", False):
        # Contract breaking changes come from the diff summary, and ``report``
        # does not hold them.
        if config.strictness == "warn":
            raise typer.Exit(code=EXIT_OK)
        raise typer.Exit(code=EXIT_FAILURE)
    else:
        raise typer.Exit(code=EXIT_DIFF_NON_BREAKING)


_IR_SHAPE_ERRORS = (AttributeError, KeyError, TypeError, ValueError)


def _compare(
    baseline_ir: dict[str, Any],
    current_ir: dict[str, Any],
    current_version: str | None,
) -> tuple[dict[str, Any], CompatibilityReport]:
    """Diff and classify two loaded IRs, or exit 2 if either is not a valid IR."""
    try:
        result = diff_ir(baseline_ir, current_ir, current_version=current_version)
        report = classify_changes(
            result, baseline_ir, current_ir, current_version=current_version
        )
    except ConfigurationError as exc:
        emit_usage_error(
            as_json=False,
            message=f"Error: {exc} Fix that IR file by hand, or regenerate it.",
        )
    except _IR_SHAPE_ERRORS as exc:
        # Each loader checks only that an IR is a JSON object. An object of
        # the wrong shape, such as a list where a mapping belongs, fails here,
        # and the command reports it as an input error.
        _abort_ir_shape(exc)
    return result, report


def _render_event_model(
    result: dict[str, Any], baseline_ir: dict[str, Any], current_ir: dict[str, Any]
) -> str:
    """Render the diff in slice vocabulary, or exit 2 if either IR is not valid."""
    try:
        return generate_event_model_diff(
            result, left_ir=baseline_ir, right_ir=current_ir
        )
    except _IR_SHAPE_ERRORS as exc:
        # The renderer reads parts of the IR, such as projectors and events,
        # that the comparison accepts in any shape.
        _abort_ir_shape(exc)


def _render_text(result: dict[str, Any], report: CompatibilityReport) -> str:
    """Render the text diff to a string, or exit 2 if either IR is not valid."""
    # The renderer reads parts of the IR, such as diagnostic messages, that the
    # comparison accepts in any shape. Capturing the output keeps a partial
    # diff off stdout when it fails part-way.
    try:
        with get_console().capture() as capture:
            _print_diff_text(result, report)
            # With no classified change left after exclusions, the verdict is
            # always FULL and carries no information.
            if (
                report.breaking_changes
                or report.safe_changes
                or report.avro_type_changes
            ):
                _print_avro_verdict(report)
    except _IR_SHAPE_ERRORS as exc:
        _abort_ir_shape(exc)
    return capture.get()


def _abort_ir_shape(exc: Exception) -> NoReturn:
    """Exit 2 for an IR that does not have the IR structure."""
    emit_usage_error(
        as_json=False,
        message=(
            "Error: could not compare the IR files, one of them does not "
            f"have the IR structure ({type(exc).__name__}: {exc}). "
            "Regenerate it with protean ir show."
        ),
    )


def _load_ir_from_git(commit: str, protean_dir: str) -> dict[str, Any]:
    """Load .protean/ir.json from a git commit, or exit 2 on error."""
    from protean.ir.git import load_ir_from_commit  # noqa: PLC0415

    ir_path = PurePosixPath(protean_dir, "ir.json").as_posix()
    try:
        return load_ir_from_commit(commit, ir_path)
    except GitError as exc:
        emit_usage_error(as_json=False, message=f"Error: {exc}")


def _load_auto_baseline(protean_dir: str) -> dict[str, Any]:
    """Load .protean/ir.json from disk, or exit 2 if it is missing or invalid."""
    try:
        stored = load_stored_ir(Path(protean_dir))
    # OSError: before Python 3.14, the existence check raises PermissionError
    # when the directory is not searchable.
    except (ValueError, OSError) as exc:
        emit_usage_error(as_json=False, message=f"Error: {exc}")

    if stored is None:
        emit_usage_error(
            as_json=False,
            message=(
                f"Error: No materialized IR found in '{protean_dir}/ir.json'.\n"
                "  Run protean ir show --domain <module> --canonical > "
                f"{protean_dir}/ir.json to generate one,\n"
                "  or use --left/--right to specify files explicitly."
            ),
        )
    ir_dict, _ = stored
    return ir_dict


_CONSOLE = Console()

_VERDICT_COLOR = {
    "FULL": "green",
    "BACKWARD": "yellow",
    "FORWARD": "yellow",
    "NONE": "red",
}


def _compatibility_block(report: CompatibilityReport) -> dict[str, Any]:
    """Return the ``compatibility`` block of the ``--format=json`` output.

    ``avro_verdict`` is the verdict for the whole domain, and ``avro_verdicts``
    gives it per element, because Avro compatibility is per subject.
    ``breaking_changes`` and ``safe_changes`` are the classified report
    entries, separate from the contract diff's ``contracts.breaking_changes``.
    ``avro_type_changes`` lists the fields that count only toward the Avro
    verdicts.
    """
    return {
        "avro_type_changes": [asdict(c) for c in report.avro_type_changes],
        "avro_verdict": report.avro_verdict,
        "avro_verdicts": report.avro_verdicts_by_element(),
        "breaking_changes": [asdict(c) for c in report.breaking_changes],
        "safe_changes": [asdict(c) for c in report.safe_changes],
    }


def _print_avro_verdict(report: CompatibilityReport) -> None:
    """Print the Avro compatibility verdict and, if not FULL, what breaks it."""
    verdict = report.avro_verdict
    color = _VERDICT_COLOR.get(verdict, "white")
    print(f"\n[bold]Avro compatibility:[/bold] [{color}]{verdict}[/{color}]")
    if verdict == "FULL" and report.is_breaking:
        # A FULL payload verdict can come with breaking changes that Avro
        # ignores, such as a visibility change from public to internal.
        print(
            "  [dim](payload-compatible, but breaking changes are present; "
            "see above)[/dim]"
        )
    for direction, change in report.avro_direction_breaks():
        print(f"  [dim]breaks {direction}:[/dim] {change.message}")


def _print_diff_text(
    result: dict[str, Any], report: CompatibilityReport | None = None
) -> None:
    """Print the diff as rich text.

    ``report`` is the classification over every persisted element. Without it,
    the only breaking changes printed are those to published-event contracts.
    """
    if _nothing_to_report(result, report):
        print("[green]No changes detected.[/green]")
        return

    summary = result.get("summary", {})
    _print_diff_header(summary)

    # Breaking changes come from the published-event contract diff and from
    # the classified report over every persisted element. Avro does not see
    # every break. Moving an event-sourced aggregate's stream category changes
    # no payload byte, so the Avro verdict stays FULL and its "breaks
    # FORWARD/BACKWARD" lines never name the move. The classified report lists
    # it. Both sources report a field break on a published event, worded
    # differently, so the break prints once, with the contract message.
    messages = breaking_change_messages(result, report)
    if messages:
        print(f"\n[bold red]Breaking Changes ({len(messages)}):[/bold red]")
        for message in messages:
            # A message can hold a field's ``pattern``, such as ``[a-z]+``.
            # ``emoji=False`` keeps a part such as ``:x:`` as text.
            get_console().print(f"  [red]! {escape(message)}[/red]", emoji=False)

    _print_element_sections(result)
    _print_contract_changes(result.get("contracts", {}))
    _print_diagnostic_changes(result.get("diagnostics", {}))
    _print_config_changes(result)

    print()


def _print_diff_header(summary: dict[str, Any]) -> None:
    """Print the checksum header and the added/removed/changed counts."""
    print(
        f"\n[bold]IR Diff[/bold]  "
        f"left={summary.get('left_checksum', '?')[:16]}  "
        f"right={summary.get('right_checksum', '?')[:16]}"
    )

    counts = summary.get("counts", {})
    print(
        f"  [green]+{counts.get('added', 0)} added[/green]  "
        f"[red]-{counts.get('removed', 0)} removed[/red]  "
        f"[yellow]~{counts.get('changed', 0)} changed[/yellow]"
    )


def _print_element_sections(result: dict[str, Any]) -> None:
    clusters = result.get("clusters", {})
    if clusters:
        print("\n[bold]Clusters[/bold]")
        _print_section_changes(clusters)

    projections = result.get("projections", {})
    if projections:
        print("\n[bold]Projections[/bold]")
        _print_section_changes(projections)

    # This section lists value objects that belong to no cluster.
    value_objects = result.get("value_objects", {})
    if value_objects:
        print("\n[bold]Value Objects[/bold]")
        _print_section_changes(value_objects)

    shared_types = result.get("shared_types", {})
    if shared_types:
        print("\n[bold]Shared Types[/bold]")
        _print_section_changes(shared_types)

    flows = result.get("flows", {})
    if flows:
        print("\n[bold]Flows[/bold]")
        for sub_name in ("domain_services", "process_managers", "subscribers"):
            sub = flows.get(sub_name, {})
            if sub:
                label = sub_name.replace("_", " ").title()
                print(f"  [dim]{label}[/dim]")
                _print_section_changes(sub, indent=4)


def _print_contract_changes(contracts: dict[str, Any]) -> None:
    """Print the published events added and removed."""
    contract_added = contracts.get("added", [])
    contract_removed = contracts.get("removed", [])
    if contract_added or contract_removed:
        print("\n[bold]Contracts[/bold]")
        for evt in contract_added:
            print(
                f"  [green]+ published event: {evt.get('type', evt.get('fqn'))}[/green]"
            )
        for evt in contract_removed:
            print(f"  [red]- published event: {evt.get('type', evt.get('fqn'))}[/red]")


def _print_diagnostic_changes(diagnostics: dict[str, Any]) -> None:
    """Print the diagnostics added and resolved."""
    if diagnostics:
        print("\n[bold]Diagnostics[/bold]")
        for diag in diagnostics.get("added", []):
            print(f"  [yellow]+ {diag['code']}: {diag['message']}[/yellow]")
        for diag in diagnostics.get("resolved", []):
            print(f"  [green]- resolved: {diag['code']}: {diag['message']}[/green]")


def _print_config_changes(result: dict[str, Any]) -> None:
    """Print the domain config and enricher changes."""
    domain_diff = result.get("domain", {})
    domain_changed = domain_diff.get("changed", {})
    if domain_changed:
        print("\n[bold]Domain Config[/bold]")
        for key, vals in sorted(domain_changed.items()):
            left, right = escape(str(vals["left"])), escape(str(vals["right"]))
            print(f"  [yellow]~ {key}: {left} → {right}[/yellow]")

    # Each kind lists its enrichers in registration order.
    enrichers_changed = result.get("enrichers", {}).get("changed", {})
    if enrichers_changed:
        print("\n[bold]Enrichers[/bold]")
        for kind, vals in sorted(enrichers_changed.items()):
            left = escape(", ".join(vals["left"] or []) or "none")
            right = escape(", ".join(vals["right"] or []) or "none")
            print(f"  [yellow]~ {kind}: {left} → {right}[/yellow]")


def _print_section_changes(
    section: dict[str, Any],
    indent: int = 2,
) -> None:
    pad = " " * indent

    for fqn, info in sorted(section.get("added", {}).items()):
        name = info.get("name", fqn.rsplit(".", 1)[-1])
        etype = info.get("element_type", "")
        label = f"{name} ({etype})" if etype else name
        print(f"{pad}[green]+ {label}[/green]")

    for fqn, info in sorted(section.get("removed", {}).items()):
        name = info.get("name", fqn.rsplit(".", 1)[-1])
        etype = info.get("element_type", "")
        label = f"{name} ({etype})" if etype else name
        print(f"{pad}[red]- {label}[/red]")

    for fqn, changes in sorted(section.get("changed", {}).items()):
        name = fqn.rsplit(".", 1)[-1]
        print(f"{pad}[yellow]~ {name}[/yellow]")
        _print_element_changes(changes, indent + 4)


def _print_element_changes(
    changes: dict[str, Any],
    indent: int,
) -> None:
    """Print field-level and attribute-level changes for an element."""
    pad = " " * indent

    if "aggregate" in changes:
        print(f"{pad}[dim]aggregate:[/dim]")
        _print_element_changes(changes["aggregate"], indent + 2)

    _print_field_changes(changes.get("fields") or {}, pad)

    # A shared type's entry is flat, so its diff names the keys directly.
    for key, vals in sorted(changes.get("changed", {}).items()):
        left, right = escape(str(vals["left"])), escape(str(vals["right"]))
        print(f"{pad}[yellow]~ {key}: {left} → {right}[/yellow]")

    options = changes.get("options", {})
    for key, vals in sorted(options.get("changed", {}).items()):
        print(f"{pad}[yellow]~ option {key}: {vals['left']} → {vals['right']}[/yellow]")

    _print_handler_changes(changes.get("handlers") or {}, pad)
    _print_invariant_changes(changes.get("invariants", {}), pad)

    for sub in (
        "entities",
        "value_objects",
        "commands",
        "events",
        "command_handlers",
        "event_handlers",
        "repositories",
        "database_models",
        "application_services",
        "projectors",
        "queries",
        "query_handlers",
    ):
        sub_changes = changes.get(sub, {})
        if sub_changes:
            label = sub.replace("_", " ")
            print(f"{pad}[dim]{label}:[/dim]")
            _print_section_changes(sub_changes, indent + 2)


def _print_field_changes(fields: dict[str, Any], pad: str) -> None:
    """Print the fields added, removed and changed on an element."""
    for name, field_info in sorted(fields.get("added", {}).items()):
        kind = field_info.get("type", field_info.get("kind", ""))
        req = ", required" if field_info.get("required") else ""
        print(f"{pad}[green]+ field: {name} ({kind}{req})[/green]")

    for name, field_info in sorted(fields.get("removed", {}).items()):
        kind = field_info.get("type", field_info.get("kind", ""))
        print(f"{pad}[red]- field: {name} ({kind})[/red]")

    for name, attrs in sorted(fields.get("changed", {}).items()):
        for attr, vals in sorted(attrs.items()):
            left, right = escape(str(vals["left"])), escape(str(vals["right"]))
            get_console().print(
                f"{pad}[yellow]~ field {name}.{attr}: {left} → {right}[/yellow]",
                emoji=False,
            )


def _print_handler_changes(handlers: dict[str, Any], pad: str) -> None:
    """Print the message types a handler started or stopped handling."""
    for type_key in sorted(handlers.get("added", {})):
        print(f"{pad}[green]+ handles: {type_key}[/green]")
    for type_key in sorted(handlers.get("removed", {})):
        print(f"{pad}[red]- handles: {type_key}[/red]")


def _print_invariant_changes(invariants: dict[str, Any], pad: str) -> None:
    """Print the pre and post invariants added, removed and changed."""
    for category in ("pre", "post"):
        cat_changes = invariants.get(category, {})
        for name in cat_changes.get("added", []):
            print(f"{pad}[green]+ invariant ({category}): {name}[/green]")
        for name in cat_changes.get("removed", []):
            print(f"{pad}[red]- invariant ({category}): {name}[/red]")
        for name in cat_changes.get("changed", {}):
            print(f"{pad}[yellow]~ invariant ({category}): {name}[/yellow]")


@app.command()
def check(
    domain: Annotated[
        str,
        typer.Option(
            "--domain",
            "-d",
            help="Path to the domain module (e.g. 'my_app.domain')",
        ),
    ] = ".",
    dir: Annotated[
        str,
        typer.Option(
            "--dir",
            help="Path to the .protean/ directory (default: auto-detect from CWD)",
        ),
    ] = ".protean",
    format: Annotated[
        str,
        typer.Option(
            "--format",
            "-f",
            help="Output format: 'text' (default) or 'json'",
        ),
    ] = "text",
) -> None:
    """Check whether the materialized IR is fresh or stale.

    Exit codes:
      0: IR is fresh (matches live domain)
      1: IR is stale (domain has changed)
      2: no materialized IR found in the given directory
      3: schema version mismatch (baseline built against a different schema version)
    """
    if format not in ("text", "json"):
        print(
            f"[red]Error:[/red] invalid --format: {format!r}. Choose from: text, json"
        )
        raise typer.Abort()

    try:
        with visible_deprecations():
            config = load_config(dir)
    except ValueError as exc:
        print(f"[red]Error:[/red] Invalid .protean/config.toml: {exc}")
        raise typer.Exit(code=2) from exc

    try:
        with stdout_to_stderr():
            result = check_staleness(domain, Path(dir), config=config)
    except NoDomainException as exc:
        print(f"[red]Error:[/red] {exc.args[0]}")
        raise typer.Exit(code=2) from exc
    except Exception as exc:
        print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(code=2) from exc

    if format == "json":
        payload = {
            "status": result.status.value,
            "domain_checksum": result.domain_checksum,
            "stored_checksum": result.stored_checksum,
            "ir_file": str(result.ir_file) if result.ir_file else None,
            "stored_version": result.stored_version,
            "current_version": result.current_version,
        }
        typer.echo(json.dumps(payload, indent=2, sort_keys=True))
    else:
        _print_check_text(result, dir)

    _exit_codes = {
        StalenessStatus.FRESH: 0,
        StalenessStatus.STALE: 1,
        StalenessStatus.NO_IR: 2,
        StalenessStatus.VERSION_MISMATCH: 3,
    }
    raise typer.Exit(code=_exit_codes[result.status])


def _print_check_text(result: StalenessResult, protean_dir: str = ".protean") -> None:
    if result.status == StalenessStatus.FRESH:
        print("[green]IR is fresh.[/green]")
        if result.domain_checksum:
            print(f"  checksum: {result.domain_checksum[:16]}…")
    elif result.status == StalenessStatus.STALE:
        _print_stale(result)
    elif result.status == StalenessStatus.VERSION_MISMATCH:
        _print_version_mismatch(result)
    else:  # NO_IR
        location = str(result.ir_file) if result.ir_file else protean_dir
        print(f"[red]No materialized IR found in '{location}'.[/red]")
        print(
            "\n  Run [bold]protean ir show --domain <module> --canonical > "
            ".protean/ir.json[/bold] to generate one."
        )


def _print_stale(result: StalenessResult) -> None:
    """Print the stale verdict with the stored and current checksums."""
    print(
        "[yellow]IR is stale: the domain has changed since last materialization.[/yellow]"
    )
    if result.stored_checksum:
        print(f"  stored:  {escape(result.stored_checksum[:16])}…")
    if result.domain_checksum:
        print(f"  current: {result.domain_checksum[:16]}…")
    if result.ir_file:
        print(f"  file:    {result.ir_file}")
    print(
        "\n  Run [bold]protean ir show --domain <module> --canonical > "
        ".protean/ir.json[/bold] to update."
    )


def _print_version_mismatch(result: StalenessResult) -> None:
    """Print the schema-version mismatch between the baseline and the current schema."""
    # ``stored_version`` comes from the file on disk. A rich-markup tag in a
    # corrupt file would raise ``MarkupError``, and this runs outside the
    # ``try`` block in ``check()``.
    stored = escape(result.stored_version or "?")
    current = escape(result.current_version or "?")
    print(
        "[yellow]IR schema version mismatch: the materialized baseline was "
        f"built against schema {stored}, but the current "
        f"schema is {current}.[/yellow]"
    )
    if result.ir_file:
        print(f"  file:    {result.ir_file}")
    print(
        "\n  Regenerate the baseline: [bold]protean ir show --domain <module> "
        "--canonical > .protean/ir.json[/bold]."
    )


def _print_summary(ir: dict[str, Any]) -> None:
    """Print the IR's element counts, clusters and diagnostics as text."""
    print(f"\n[bold]Domain:[/bold] {ir['domain']['name']}")
    print(f"[bold]IR Version:[/bold] {ir['ir_version']}")
    print(f"[bold]Checksum:[/bold] {ir['checksum']}")
    print()

    table = Table(title="Element Counts")
    table.add_column("Element Type", style="cyan")
    table.add_column("Count", justify="right", style="green")

    for etype, fqn_list in sorted(ir.get("elements", {}).items()):
        table.add_row(etype, str(len(fqn_list)))

    print(table)

    clusters = ir.get("clusters", {})
    if clusters:
        print(f"\n[bold]Clusters:[/bold] {len(clusters)}")
        for _cluster_fqn, cluster in sorted(clusters.items()):
            agg_name = cluster["aggregate"]["name"]
            entity_count = len(cluster.get("entities", {}))
            vo_count = len(cluster.get("value_objects", {}))
            cmd_count = len(cluster.get("commands", {}))
            evt_count = len(cluster.get("events", {}))
            print(
                f"  {agg_name}: "
                f"{entity_count} entities, {vo_count} VOs, "
                f"{cmd_count} commands, {evt_count} events"
            )

    diagnostics = ir.get("diagnostics", [])
    if diagnostics:
        print(f"\n[bold yellow]Diagnostics:[/bold yellow] {len(diagnostics)}")
        for diag in diagnostics:
            print(f"  [{diag['level']}] {diag['code']}: {diag['message']}")
