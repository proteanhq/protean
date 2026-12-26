"""The ``protean add`` command."""

from typing import Annotated

import typer

from protean.scaffold import (
    AddPlanError,
    ApplyError,
    apply_plan,
    plan_add_slice,
    render_preview,
)

# Exit code 2 means a usage error across the CLI, as in Click.
_EXIT_USAGE = 2

# An apply failure is not a usage error, so it exits 1.
_EXIT_FAILURE = 1


def add(
    element_type: Annotated[
        str,
        typer.Argument(help="The element type to add. Only 'aggregate' for now."),
    ],
    name: Annotated[
        str,
        typer.Argument(help="The aggregate name, e.g. 'Order'."),
    ],
    path: Annotated[
        str,
        typer.Option(
            "--path",
            "-p",
            help="Project directory to plan against (default: current directory).",
        ),
    ] = ".",
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Preview the plan without writing anything.",
        ),
    ] = False,
    apply: Annotated[
        bool,
        typer.Option(
            "--apply",
            help="Write the plan to disk (the default). Cannot be used with --dry-run.",
        ),
    ] = False,
) -> None:
    """Scaffold a new element slice, or preview the plan with ``--dry-run``.

    Only ``aggregate`` is supported. The slice holds the package
    ``__init__.py``, the aggregate and its identity type, its create command,
    its created event and the command handler. It also holds a projector and a
    projection that consume the created event. ``protean verify`` passes on the
    new slice.

    The command does not overwrite an existing file. When a target exists, the
    command exits 1. When a write fails partway, the command removes what it
    wrote and exits 1. The error names anything it could not remove. An
    unsupported element type, an invalid name, a project it cannot resolve, or
    ``--dry-run`` with ``--apply`` exits 2.
    """
    # One flag previews and the other writes, so the pair is a usage error.
    if dry_run and apply:
        typer.echo("Error: --dry-run and --apply cannot be used together.")
        raise typer.Exit(code=_EXIT_USAGE)

    try:
        plan = plan_add_slice(path, element_type, name)
    except AddPlanError as exc:
        # Every planning failure comes from the arguments or the project layout.
        # typer.echo prints bracketed tokens such as `Annotated[str, Field(...)]`
        # as they are. Rich's print parses them as markup.
        typer.echo(f"Error: {exc}")
        raise typer.Exit(code=_EXIT_USAGE) from exc

    if dry_run:
        typer.echo(render_preview(plan))
        return

    try:
        written = apply_plan(path, plan)
    except ApplyError as exc:
        # The applier has already rolled back a partial write, and its error
        # names anything it could not remove.
        typer.echo(f"Error: {exc}")
        raise typer.Exit(code=_EXIT_FAILURE) from exc

    typer.echo(_format_applied(written))


def _format_applied(written: tuple[str, ...]) -> str:
    count = len(written)
    noun = "file" if count == 1 else "files"
    lines = [f"Wrote {count} {noun}:"]
    lines.extend(f"  {path}" for path in written)
    return "\n".join(lines)
