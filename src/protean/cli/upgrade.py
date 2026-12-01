"""The ``protean upgrade-check`` command, which reports what to review before upgrading Protean."""

import json
import re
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
    emit_usage_error,
    route_logs_to_stderr,
    stdout_to_stderr,
)
from protean.domain import Domain
from protean.exceptions import NoDomainException
from protean.upgrade import UpgradeFinding, run_upgrade_checks
from protean.upgrade_opportunities import run_opportunity_checks
from protean.utils.domain_discovery import derive_domain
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


@handle_cli_exceptions("upgrade-check")
def upgrade_check(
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
            help="Output format: 'rich' (default) or 'json'",
        ),
    ] = "rich",
    opportunities: Annotated[
        bool,
        typer.Option(
            "--opportunities",
            help=(
                "Report shipped capability the domain still hand-rolls, instead "
                "of upgrade-readiness changes"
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
    """Report changes to review before upgrading Protean.

    With --opportunities, reports instead the shipped capabilities that the
    domain still implements by hand.

    The upgrade checks cover the changes of every past release. They inspect
    the domain and, where reachable, its live database schema. Each finding names the release its change came from and
    gives a remediation. Nothing is applied: a schema change comes as SQL for
    you to review and run.

    Exit codes:
      0: clean, or info findings only
      1: warning findings, including a check that could not complete
         (CHECK_FAILED)
      2: usage or environment error, such as a bad option or a domain that
         does not load or initialize (message on stderr, stdout empty)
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

    _validate_options(format, opportunities, pinned_version)
    derived_domain = _load_domain(domain)
    findings = _collect_findings(
        derived_domain, opportunities, pinned_version, parent_obj
    )

    if format == "json":
        typer.echo(json.dumps([f.as_dict() for f in findings], indent=2))
    else:
        _print_rich(derived_domain.name, findings)

    if any(f.level == "warning" for f in findings):
        raise typer.Exit(code=EXIT_FAILURE)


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
    """Import the domain at ``domain_path``, or exit with code 2 and a message on stderr."""
    try:
        with stdout_to_stderr():
            derived_domain = derive_domain(domain_path)
    except NoDomainException as exc:
        msg = f"Error loading Protean domain: {exc.args[0]}"
        logger.error(msg)
        emit_usage_error(as_json=False, message=msg)
    except (Exception, SystemExit) as exc:
        # Importing user code can raise anything. Discovery converts only
        # ``ImportError`` to ``NoDomainException``. Any other exception at
        # import, such as a ``SyntaxError``, a ``RuntimeError`` or a
        # ``sys.exit`` call, still means the domain did not load. The traceback
        # goes to stderr at debug level.
        logger.debug("domain import failed", exc_info=True)
        msg = f"Error loading Protean domain: {_describe(exc)}"
        logger.error(msg)
        emit_usage_error(as_json=False, message=msg)

    # Discovery returns None when no path is given and nothing is found.
    if derived_domain is None:
        emit_usage_error(
            as_json=False, message="Error loading Protean domain: no domain found."
        )
    return derived_domain


def _collect_findings(
    derived_domain: Domain,
    opportunities: bool,
    pinned_version: str | None,
    parent_obj: dict[str, Any],
) -> list[UpgradeFinding]:
    """Apply the domain's logging settings, then run the checks for the selected mode.

    The function exits with code 2 on stderr, before anything is printed to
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
        logger.debug("upgrade-check failed", exc_info=True)
        emit_usage_error(as_json=False, message=f"Error: {_describe(exc)}")


def _describe(exc: BaseException) -> str:
    """Return the exception's type and message, so an empty message still names what failed."""
    return f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__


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
