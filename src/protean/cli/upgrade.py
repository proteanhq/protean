"""The ``protean upgrade`` command, which rewrites old forms and reports what to review before upgrading Protean."""

import json
import re
from pathlib import Path
from typing import Annotated, Any

import structlog
import typer
from rich import print
from rich.markup import escape

from protean import __version__
from protean.cli._helpers import (
    CTX_LOG_CONFIGURED,
    apply_domain_logging,
    handle_cli_exceptions,
)
from protean.cli.result import (
    EXIT_FAILURE,
    describe_exception,
    emit_usage_error,
    route_logs_to_stderr,
    stdout_to_stderr,
)
from protean.domain import Domain
from protean.exceptions import NoDomainException
from protean.upgrade import UpgradeFinding, run_upgrade_checks
from protean.upgrade_opportunities import (
    run_opportunity_checks,
    run_source_opportunity_checks,
)
from protean.upgrade_rewrite import FileResult, OldForm, WriteError, scan, write
from protean.upgrade_rewrite.findings import display_path
from protean.utils.domain_discovery import _find_module_paths, derive_domain
from protean.utils.logging import get_logger

logger = get_logger(__name__)

_LEVEL_STYLE = {"warning": "[yellow]warning[/yellow]", "info": "[cyan]info[/cyan]"}

# A pinned version is MAJOR.MINOR with an optional patch and an optional
# release tag: 0.16, 0.16.3, 0.15.0rc1, 0.17.0.dev1. Only the PEP 440 tags
# (a/b/rc/dev/post) with a numeric suffix are accepted, so a typo such as
# "0.16latest" fails at once.
_PINNED_VERSION_RE = re.compile(
    r"^\d+\.\d+(\.\d+)?((a|b|rc)\d+|\.?(dev|post)\d+)?$",
)


class _DomainError(Exception):
    """The domain named by ``--domain`` failed to load or to run its checks."""


@handle_cli_exceptions("upgrade")
def upgrade(
    ctx: typer.Context,
    path: Annotated[
        Path,
        typer.Argument(help="Folder or .py file to rewrite or check"),
    ],
    check: Annotated[
        bool,
        typer.Option(
            "--check",
            help="List the old forms and write no file",
        ),
    ] = False,
    domain: Annotated[
        str | None,
        typer.Option(
            "--domain",
            "-d",
            help=(
                "Path to the domain module (e.g. 'my_app.domain'), to run the "
                "readiness checks too. Only with --check"
            ),
        ),
    ] = None,
    format: Annotated[
        str | None,
        typer.Option(
            "--format",
            "-f",
            help="Output format: 'rich' (default) or 'json'. Only with --check",
        ),
    ] = None,
    opportunities: Annotated[
        bool,
        typer.Option(
            "--opportunities",
            help=(
                "Report shipped capability the domain still hand-rolls, instead "
                "of upgrade-readiness changes. Only with --check and --domain"
            ),
        ),
    ] = False,
    pinned_version: Annotated[
        str | None,
        typer.Option(
            "--pinned-version",
            help=(
                "Version the domain is pinned to, for --opportunities "
                "(default: the installed Protean)"
            ),
        ),
    ] = None,
) -> None:
    """Rewrite the old forms under PATH as the forms of this release.

    The command reads the source and imports none of it. It rewrites each
    element decorator, element call such as ``domain.aggregate(Order)``,
    ``register()`` call that passes options or sits in the domain's folder,
    call that registers a database model, ``Base*`` name and supported type-named
    field function assigned directly in a class body. It moves ``schema_name``,
    ``Index.from_sql(...)`` and the ``referenced_as`` of a field function from an
    element to its database models. It writes a model when the element has none for
    the database type that a stored name needs. It rewrites a call to a
    generated child method, such as ``order.add_items(item)``, as list code when
    the source shows the class of the object and, for ``add_items``, a new child.
    It writes the class that ``ValueObjectFromEntity`` or
    ``value_object_from_entity()`` built. It lists each form it leaves
    unchanged. It also lists each old form that needs a fix by hand, such as a
    positional argument to an element class. Behaviour findings report changes that
    the rewrite's exit code leaves out.

    With --check, the command lists each old form with its fix, each
    behaviour finding, and each file it cannot parse or read, and writes no
    file. With --check and --domain, it also loads the domain and runs the
    readiness checks, or with --opportunities the opportunity checks. When an old
    form keeps the domain from loading, the opportunity checks read the files under
    PATH.

    Exit codes:
      0: nothing left to change, or only behaviour findings and info findings
      1: an old form, a form left unchanged, a file that does not read or
         parse, a warning readiness finding, or a check that could not complete
         (CHECK_FAILED)
      2: usage or environment error, such as a bad option, a missing path or,
         when the tree holds no old form and every file reads and parses, a
         domain that does not load
         (message on stderr, stdout empty)
    """
    _validate_mode(check, domain, format, opportunities, pinned_version)
    _validate_options(format or "rich", opportunities, pinned_version)
    if path is None:
        # Typer 0.16 passes None for a missing argument under Click 8.5.
        emit_usage_error(as_json=False, message="Missing argument 'PATH'.")
    if not path.exists():
        emit_usage_error(as_json=False, message=f"Path not found: {path}")
    if path.is_file() and path.suffix != ".py":
        emit_usage_error(
            as_json=False, message=f"Not a Python file or a folder: {path}"
        )
    if check:
        _check(ctx, path, domain, format or "rich", opportunities, pinned_version)
    else:
        _rewrite(path)


def _validate_mode(
    check: bool,
    domain: str | None,
    format: str | None,
    opportunities: bool,
    pinned_version: str | None,
) -> None:
    """Exit with code 2 when an option is given outside its mode."""
    if not check:
        given = {
            "--domain": domain is not None,
            "--format": format is not None,
            "--opportunities": opportunities,
            "--pinned-version": pinned_version is not None,
        }
        for name in (name for name, value in given.items() if value):
            emit_usage_error(
                as_json=False, message=f"{name} applies only with --check."
            )
    elif domain is None:
        given = {
            "--opportunities": opportunities,
            "--pinned-version": pinned_version is not None,
        }
        for name in (name for name, value in given.items() if value):
            emit_usage_error(
                as_json=False,
                message=f"{name} applies only with --domain, because it checks the loaded domain.",
            )


def _rewrite(path: Path) -> None:
    results = scan(path)
    try:
        written = write(results)
    except WriteError as exc:
        emit_usage_error(as_json=False, message=str(exc))
    left = [form for result in results for form in result.left]
    for result in written:
        typer.echo(f"rewrote {display_path(result.path)}")
    for form in left:
        typer.echo(form.line)
    behaviour = [form for result in results for form in result.forms if form.behaviour]
    for form in behaviour:
        typer.echo(form.line)
    typer.echo(f"{len(written)} file(s) rewritten, {len(left)} form(s) left unchanged")
    if left:
        raise typer.Exit(code=EXIT_FAILURE)


def _check(
    ctx: typer.Context,
    path: Path,
    domain: str | None,
    format: str,
    opportunities: bool,
    pinned_version: str | None,
) -> None:
    results = scan(path)
    forms = [form for result in results for form in result.forms]
    name: str | None = None
    findings: list[UpgradeFinding] = []
    if domain is not None:
        name, findings = _checked_readiness(
            ctx, path, domain, results, opportunities, pinned_version
        )
    if format == "json":
        entries = [form.finding.as_dict() for form in forms]
        entries.extend(f.as_dict() for f in findings)
        typer.echo(json.dumps(entries, indent=2))
    else:
        for form in forms:
            typer.echo(form.line)
        old_forms = [form for form in forms if not form.behaviour]
        typer.echo(
            f"{len(old_forms)} old form(s) found"
            if old_forms
            else "No old forms found."
        )
        if name is not None:
            _print_rich(name, findings)
    if any(not form.behaviour for form in forms) or any(
        f.level == "warning" for f in findings
    ):
        raise typer.Exit(code=EXIT_FAILURE)


def _checked_readiness(
    ctx: typer.Context,
    path: Path,
    domain: str,
    results: list[FileResult],
    opportunities: bool,
    pinned_version: str | None,
) -> tuple[str | None, list[UpgradeFinding]]:
    """Return the name of the domain and its findings.

    A domain that fails to load exits with code 2 when the tree holds no
    finding, or only behaviour findings. With any other finding, the failure is
    a note on stderr, because an old form or a file Python cannot parse or read
    can be why the domain fails. The
    opportunity checks then read the files under ``path``, and the name is
    ``domain`` when they report a finding and ``None`` when they report none.
    """
    try:
        loaded, findings = _readiness(ctx, domain, opportunities, pinned_version)
    except _DomainError as exc:
        forms = [form for r in results for form in r.forms if not form.behaviour]
        if not forms:
            emit_usage_error(as_json=False, message=str(exc))
        typer.echo(f"{exc}\n{_load_note(path, forms)}", err=True)
        if not opportunities:
            return None, []
        findings = _source_opportunities(path, domain, results, pinned_version)
        return domain if findings else None, findings
    return loaded.name, findings


def _source_opportunities(
    path: Path, domain: str, results: list[FileResult], pinned_version: str | None
) -> list[UpgradeFinding]:
    """Run the opportunity checks on the files that ``scan`` parsed."""
    trees = [
        (display_path(result.path), result.source.tree)
        for result in results
        if result.source is not None
    ]
    places = [module for _, module in _find_module_paths(domain)] or [path.resolve()]
    folder = places[0] if places[0].is_dir() else places[0].parent
    return run_source_opportunity_checks(
        trees, str(folder), pinned_version or __version__
    )


def _load_note(path: Path, forms: list[OldForm]) -> str:
    """Return what must change in the listed files before the domain can load."""
    old = [form for form in forms if form.is_old_form]
    by_hand = "you change each form that the fix leaves to you"
    if not old:
        return "The domain can load once Python can read and parse each file listed."
    if all(form.left for form in old):
        return f"The domain can load once {by_hand}."
    rewrite = f"`protean upgrade {path}` rewrites the old forms"
    if any(form.left for form in old):
        return f"The domain can load once {rewrite} and {by_hand}."
    return f"The domain loads once {rewrite}."


def _readiness(
    ctx: typer.Context,
    domain: str,
    opportunities: bool,
    pinned_version: str | None,
) -> tuple[Domain, list[UpgradeFinding]]:
    """Load the domain and run the readiness or opportunity checks.

    Raises:
        _DomainError: When the domain fails to load, to initialize or to run
            the checks.
    """
    # ``route_logs_to_stderr`` runs before ``derive_domain`` imports the
    # domain module.
    # Unconfigured structlog would print to stdout, and an error run must leave
    # stdout empty.
    parent_obj = ctx.obj or {}
    route_logs_to_stderr(
        log_already_configured=bool(parent_obj.get(CTX_LOG_CONFIGURED))
    )
    # A logger first used while the domain imports would cache the current
    # processor chain and keep it after apply_domain_logging adds the
    # [logging].redact processor. configure_logging turns the cache back on.
    structlog.configure(cache_logger_on_first_use=False)
    derived_domain = _load_domain(domain)
    findings = _collect_findings(
        derived_domain, opportunities, pinned_version, parent_obj
    )
    return derived_domain, findings


def _validate_options(
    format: str, opportunities: bool, pinned_version: str | None
) -> None:
    """Exit with code 2, with a message on stderr, when the options do not form a valid command."""
    if format not in ("rich", "json"):
        emit_usage_error(
            as_json=False,
            message=f"Invalid --format: {format!r}. Use 'rich' or 'json'.",
        )

    if pinned_version is not None and not opportunities:
        emit_usage_error(
            as_json=False,
            message="--pinned-version applies only with --opportunities.",
        )

    if pinned_version is not None and not _PINNED_VERSION_RE.match(pinned_version):
        emit_usage_error(
            as_json=False,
            message=(
                f"Invalid --pinned-version: {pinned_version!r}. "
                "Use a version like '0.16', '0.16.3', or '0.16.0rc1'."
            ),
        )


def _load_domain(domain_path: str) -> Domain:
    """Import the domain at ``domain_path``.

    Raises:
        _DomainError: When the domain fails to import or none is found.
    """
    try:
        with stdout_to_stderr():
            derived_domain = derive_domain(domain_path)
    except NoDomainException as exc:
        msg = f"Error loading Protean domain: {exc.args[0]}"
        logger.error(msg)
        raise _DomainError(msg) from exc
    except (Exception, SystemExit) as exc:
        # Importing user code can raise anything. Discovery converts only
        # ``ImportError`` to ``NoDomainException``. Any other exception at
        # import, such as a ``SyntaxError``, a ``RuntimeError`` or a
        # ``sys.exit`` call, still means the domain did not load. The traceback
        # goes to stderr at debug level.
        logger.debug("domain import failed", exc_info=True)
        msg = f"Error loading Protean domain: {describe_exception(exc)}"
        logger.error(msg)
        raise _DomainError(msg) from exc

    # Discovery returns None when no path is given and nothing is found.
    if derived_domain is None:
        raise _DomainError("Error loading Protean domain: no domain found.")
    return derived_domain


def _collect_findings(
    derived_domain: Domain,
    opportunities: bool,
    pinned_version: str | None,
    parent_obj: dict[str, Any],
) -> list[UpgradeFinding]:
    """Apply the domain's logging settings, then run the checks for the selected mode.

    The function raises ``_DomainError``, before anything is printed to
    stdout, on these errors:

    - an error in the domain's ``[logging]`` settings
    - an error while initializing the domain
    - an error that a single check does not catch and report as
      ``CHECK_FAILED``
    """
    try:
        # ``route_logs_to_stderr`` installed a root handler, so ``Domain.init``
        # skips its own logging setup, and the ``[logging]`` settings (redact,
        # level, log_dir) apply here. The CLI's logging flags take precedence.
        apply_domain_logging(derived_domain, parent_obj)
        if opportunities:
            # The opportunity detectors only read the domain's source from
            # disk through ``SourceProvider``. Initializing adapters would make
            # this mode fail or hang whenever the databases and brokers are down.
            return run_opportunity_checks(derived_domain, pinned_version or __version__)
        # The live-schema checks, such as the outbox table diff, need an
        # initialized domain to inspect the configured databases.
        with derived_domain.domain_context():
            with stdout_to_stderr():
                derived_domain.init(traverse=True)
            return run_upgrade_checks(derived_domain)
    except (Exception, SystemExit) as exc:
        # User domain code can raise anything, including ``typer.Exit`` or
        # ``typer.Abort`` (both ``RuntimeError``), whose own exit code would read
        # as clean or as warnings. The handler also catches a bug in Protean's
        # check framework, so the traceback goes to stderr at debug level.
        logger.debug("upgrade checks failed", exc_info=True)
        raise _DomainError(f"Error: {describe_exception(exc)}") from exc


def _print_rich(domain_name: str, findings: list[UpgradeFinding]) -> None:
    warnings = sum(1 for f in findings if f.level == "warning")
    infos = sum(1 for f in findings if f.level == "info")

    if not findings:
        print(
            f"\n  Domain: [bold]{escape(domain_name)}[/bold]  [bold green]READY[/bold green]"
        )
        print("  No upgrade actions detected.\n")
        return

    print(
        f"\n  Domain: [bold]{escape(domain_name)}[/bold]  [bold yellow]REVIEW[/bold yellow]"
    )
    parts = []
    if warnings:
        parts.append(f"[yellow]{warnings} warning(s)[/yellow]")
    if infos:
        parts.append(f"[cyan]{infos} info(s)[/cyan]")
    print(f"  {', '.join(parts)}\n")

    for f in findings:
        _print_finding(f)


def _print_finding(f: UpgradeFinding) -> None:
    marker = "[yellow]![/yellow]" if f.level == "warning" else "[cyan]i[/cyan]"
    loc = f" [dim]({escape(f.element)})[/dim]" if f.element else ""
    print(f"  {marker} [bold]{escape(f.title)}[/bold]{loc}")
    print(f"    [dim]{escape(f.code)}[/dim]  {escape(f.detail)}")
    print(f"    [green]Remediation:[/green] {escape(f.remediation)}")
    if f.sql:
        print("    [green]Generated SQL:[/green]")
        for line in f.sql.splitlines():
            print(f"      [dim]{escape(line)}[/dim]")
    print()
