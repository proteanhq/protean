"""The ``protean dx`` commands for a project's agent files and the Claude Code plugin tree."""

from __future__ import annotations

import difflib
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Literal

import typer
from rich import print
from rich.markup import escape

from protean.cli.result import EXIT_FAILURE, EXIT_OK, EXIT_USAGE

if TYPE_CHECKING:
    from protean.dx import ApplyResult, ApplyStatus, ManagedFile

app = typer.Typer(no_args_is_help=True)

_PATH_OPTION = typer.Option(
    "--path",
    "-p",
    help="Project directory to write into or check. Defaults to the current directory.",
)


@app.callback()
def callback() -> None:
    """Install and maintain Protean's agent-facing files in a project."""


@app.command()
def install(path: Annotated[str, _PATH_OPTION] = ".") -> None:
    """Write the canonical files and the per-editor files.

    The canonical files are AGENTS.md, the CLAUDE.md bridge and the .mcp.json
    registration. The per-editor files are the Cursor rule file, the Copilot
    instructions and the opencode config. The command creates a missing file
    and refreshes Protean's managed region in an existing one, so a second run
    is safe. Protean owns a marked block in each Markdown file, a key path in
    ``.mcp.json`` and ``opencode.json``, and the whole Cursor rule file. An
    existing ``.mcp.json`` or ``opencode.json`` keeps the user's other servers.
    A region the user edited by hand is reported as a conflict and left as it
    is. The command then exits non-zero.

    Run it to add ``.mcp.json`` and the per-editor files to a project.
    ``refresh`` re-renders only the files the project already has.
    """
    _apply(path)


@app.command()
def refresh(path: Annotated[str, _PATH_OPTION] = ".") -> None:
    """Re-render the managed blocks to the installed framework version.

    Run it after upgrading Protean. It makes the same writes as ``install`` to
    the files the project already has: AGENTS.md, the CLAUDE.md bridge, and
    each optional file on disk or recorded in ``.protean/dx-state.json``. A
    project that ``protean new`` created has only AGENTS.md and the bridge. A
    refresh of it adds no ``.mcp.json`` and no per-editor file.
    """
    _apply(path, only_installed_optional=True)


@app.command()
def diff(path: Annotated[str, _PATH_OPTION] = ".") -> None:
    """Show what install would change, and write nothing."""
    _diff(path)


@app.command()
def check(path: Annotated[str, _PATH_OPTION] = ".") -> None:
    """Exit non-zero when a file has drifted from the installed version.

    The command writes nothing. It checks the files ``refresh`` writes:
    AGENTS.md, the CLAUDE.md bridge, and each optional file on disk or recorded
    in ``.protean/dx-state.json``. A file has drifted when it is missing, its
    managed region is stale, or the user edited inside the region. Run it in CI
    to fail a build when a project's agent files no longer match the installed
    framework version.
    """
    _check(path)


@app.command(name="build-plugin")
def build_plugin(
    output: Annotated[
        str,
        typer.Option(
            "--output",
            "-o",
            help="Directory to write the plugin tree into. Defaults to the current directory.",
        ),
    ] = ".",
    check: Annotated[
        bool,
        typer.Option(
            "--check",
            help=(
                "Compare the committed plugin tree against a fresh render, "
                "write nothing, and exit non-zero on drift."
            ),
        ),
    ] = False,
) -> None:
    """Render the packaged skills into the Claude Code plugin tree.

    The command writes ``.claude-plugin/marketplace.json`` and the
    ``plugins/protean/`` tree, stamped with the installed framework version. It
    rewrites the tree to match the render. It also deletes each file that a
    removed skill left behind. With ``--check``, it renders in memory and compares the
    result byte for byte with the committed tree. It then writes nothing, and
    exits ``1`` on any drift.
    """
    if check:
        _check_plugin(output)
    else:
        _write_plugin_tree(output)


def _plugin_version() -> str:
    """Return the framework version the plugin tree is stamped to, or exit ``2``.

    Reading the pack version fails only when the pack is stripped or unreadable
    (a zip-imported wheel with the data removed). Surface that as the same clean
    environment error (exit ``2``) the other verbs give, not a raw traceback.
    """
    from protean.dx.pack import PACK_VERSION  # noqa: PLC0415

    return PACK_VERSION


def _write_plugin_tree(output: str) -> None:
    """Write the plugin tree under ``output``, or exit ``2`` when the write fails."""
    from protean.dx.plugin import write_plugin  # noqa: PLC0415

    root = _project_root(output)
    try:
        write_plugin(root, _plugin_version())
    except OSError as exc:
        print(f"[red]error[/red] could not write the plugin tree: {escape(str(exc))}")
        raise typer.Exit(code=EXIT_USAGE) from exc
    print(f"[green]Wrote the Claude Code plugin tree under {escape(str(root))}[/green]")


def _check_plugin(output: str) -> None:
    """Report drift between the committed plugin tree and a fresh render.

    Writes nothing. Exits ``2`` when *output* is not a directory, ``1`` when the
    committed tree drifts from the render (a file missing, stale, or orphaned),
    ``0`` when it matches byte for byte.
    """
    from protean.dx.plugin import plugin_drift  # noqa: PLC0415

    root = _project_root(output)
    drift = plugin_drift(root, _plugin_version())
    if drift:
        for line in drift:
            print(f"[yellow]drift[/yellow] {escape(line)}")
        print(
            "[yellow]Drift detected.[/yellow] Run `protean dx build-plugin` to "
            "regenerate the tree."
        )
        raise typer.Exit(code=EXIT_FAILURE)
    print("[green]Plugin tree is up to date.[/green]")
    raise typer.Exit(code=EXIT_OK)


def _project_root(path: str) -> Path:
    """Return ``path`` as the project root, or exit ``2`` when it is not a directory.

    Every command refuses such a path with the same error. A mistyped path
    never receives a write. Without the check, each target would read as
    absent. ``diff`` would then exit ``0``, ``check`` ``1`` and ``install``
    ``2``.
    """
    root = Path(path)
    if not root.is_dir():
        print(f"[red]error[/red] {escape(path)} is not a directory")
        raise typer.Exit(code=EXIT_USAGE)
    return root


def _render_managed_files() -> tuple[ManagedFile, ...]:
    """Build the managed files for the installed version, or exit ``2`` on failure.

    A stripped or unreadable pack, such as a zip-imported wheel with the data
    removed, fails here, before any write to a target.
    """
    # Importing here keeps ``protean --help`` from loading the dx package and
    # the diagnostics registry.
    from protean.dx.pack import PACK_VERSION  # noqa: PLC0415
    from protean.dx.renderers import managed_files  # noqa: PLC0415

    # Every render failure is an environment error, such as an unreadable pack,
    # a registry error or a body that fails ``ManagedBlock`` validation. Each one
    # exits ``2`` with one line in place of a traceback.
    try:
        return managed_files(PACK_VERSION)
    except Exception as exc:
        print(f"[red]error[/red] could not render the dx files: {escape(str(exc))}")
        raise typer.Exit(code=EXIT_USAGE) from exc


def _recorded_targets(root: Path) -> frozenset[str] | None:
    """Return the targets ``.protean/dx-state.json`` records, or ``None`` on error.

    A corrupt or unreadable state file, or a symlinked state path, prints one
    error line, and the caller then exits ``2``. Without this check, every
    optional target would read as not installed and be skipped without a
    warning.
    """
    from protean.dx import ManagedFileError, load_state  # noqa: PLC0415

    try:
        return frozenset(load_state(root).entries)
    except (ValueError, ManagedFileError) as exc:
        print(_error_line(".protean/dx-state.json", exc))
        return None


def _in_scope(target: str, status: ApplyStatus, recorded: frozenset[str]) -> bool:
    """Return whether ``target`` is in the scope that ``refresh`` and ``check`` use.

    The scope holds each target in :data:`~protean.dx.renderers.REQUIRED_TARGETS`
    and each optional target already installed. An optional target is installed
    when it is on disk or recorded in ``.protean/dx-state.json``. A target on
    disk has a ``status`` other than ``CREATE``.
    """
    from protean.dx import ApplyStatus  # noqa: PLC0415
    from protean.dx.renderers import REQUIRED_TARGETS  # noqa: PLC0415

    if target in REQUIRED_TARGETS or target in recorded:
        return True
    return status is not ApplyStatus.CREATE


def _apply(path: str, *, only_installed_optional: bool = False) -> None:
    """Apply every managed file under ``path`` and print each target's outcome.

    A conflict on one file does not stop the writes to the others. Exits ``2``
    when the pack cannot render, the state file is corrupt, or a target is
    refused. A refused target is unreadable, malformed, a symlink or outside
    the root. Exits ``1`` when any block conflicts.

    ``refresh`` sets ``only_installed_optional``. The call then writes only the
    scope that :func:`_in_scope` defines. ``install`` writes every target.
    """
    root = _project_root(path)
    had_conflict = False
    had_error = False

    recorded: frozenset[str] = frozenset()
    if only_installed_optional:
        scoped = _recorded_targets(root)
        if scoped is None:
            raise typer.Exit(code=EXIT_USAGE)
        recorded = scoped

    for managed_file in _render_managed_files():
        outcome = _apply_one(root, managed_file, only_installed_optional, recorded)
        had_error = had_error or outcome == "error"
        had_conflict = had_conflict or outcome == "conflict"

    if had_error:
        raise typer.Exit(code=EXIT_USAGE)
    if had_conflict:
        raise typer.Exit(code=EXIT_FAILURE)


def _apply_one(
    root: Path,
    managed_file: ManagedFile,
    only_installed_optional: bool,
    recorded: frozenset[str],
) -> Literal["applied", "skipped", "conflict", "error"]:
    """Apply one managed file, print its outcome line, and return the outcome.

    ``"skipped"`` means the target is out of the installed scope and nothing
    was printed.
    """
    from protean.dx import (  # noqa: PLC0415
        ManagedFileConflict,
        ManagedFileError,
        apply_managed_file,
        diff_managed_file,
    )

    if only_installed_optional:
        # ``check`` also reads the scope from ``diff_managed_file``. ``refresh``
        # then writes the set that ``check`` verifies. ``diff_managed_file``
        # raises for a refused target, and the error prints here. A refused
        # target is never skipped as not installed.
        try:
            pending = diff_managed_file(root, managed_file)
        except ManagedFileError as exc:
            print(_error_line(managed_file.target, exc))
            return "error"
        if not _in_scope(managed_file.target, pending.status, recorded):
            return "skipped"
    try:
        result = apply_managed_file(root, managed_file)
    except ManagedFileConflict as exc:
        print(
            f"[red]conflict[/red] {escape(exc.target)}: "
            f"{escape(_conflict_hint(managed_file))}"
        )
        return "conflict"
    except ManagedFileError as exc:
        print(_error_line(managed_file.target, exc))
        return "error"
    print(_applied_line(result, managed_file))
    return "applied"


def _scan(
    path: str, *, show_diff: bool = False, only_installed_optional: bool = False
) -> tuple[bool, bool, bool]:
    """Diff every managed file under *path* and print each target's pending line.

    Writes nothing.

    Args:
        path: The project directory.
        show_diff: Also print a unified diff of the pending change under each
            target's line.
        only_installed_optional: Report only the installed scope (see
            :func:`_in_scope`): the required baseline plus optional targets
            already installed. A refused target is reported either way.

    Returns:
        ``(had_error, drifted, had_conflict)``. ``had_error`` is set when a
        target is refused or the pack cannot render. ``drifted`` is set when any
        reported target is not ``NO_CHANGE``. ``had_conflict`` is set when any
        target's managed block was edited by hand.
    """
    from protean.dx import (  # noqa: PLC0415
        ApplyStatus,
        ManagedFileError,
        diff_managed_file,
    )

    root = _project_root(path)
    had_error = False
    drifted = False
    had_conflict = False

    recorded: frozenset[str] = frozenset()
    if only_installed_optional:
        scoped = _recorded_targets(root)
        if scoped is None:
            return True, False, False
        recorded = scoped

    for managed_file in _render_managed_files():
        # ``diff_managed_file`` runs the path checks, such as a path outside the
        # root or a symlink in the path. It reports ``CREATE`` only for an
        # absent target. ``check`` reads the scope from its result, so ``check``
        # runs those path checks for every target.
        try:
            result = diff_managed_file(root, managed_file)
        except ManagedFileError as exc:
            had_error = True
            print(_error_line(managed_file.target, exc))
            continue
        if only_installed_optional and not _in_scope(
            managed_file.target, result.status, recorded
        ):
            continue
        if result.status is not ApplyStatus.NO_CHANGE:
            drifted = True
        if result.status is ApplyStatus.CONFLICT:
            had_conflict = True
        _print_pending(root, result, managed_file, show_diff)
    return had_error, drifted, had_conflict


def _print_pending(
    root: Path, result: ApplyResult, managed_file: ManagedFile, show_diff: bool
) -> None:
    """Print a target's pending line, and its unified diff when *show_diff* is set."""
    print(_pending_line(result, managed_file))
    if show_diff:
        body = _unified_diff(root, result)
        if body:
            # ``typer.echo`` skips rich markup, so a bracket in the diff prints
            # as text.
            typer.echo(body)


def _unified_diff(root: Path, result: ApplyResult) -> str:
    """Return a unified diff of what applying *result* would change, or ``""``.

    Compares the target's current bytes against the content the writer would
    write. Empty for ``NO_CHANGE`` and ``CONFLICT`` (``result.content`` is
    ``None``) and when the target cannot be read.
    """
    if result.content is None:
        return ""
    target_path = root / result.target
    try:
        current = (
            target_path.read_text(encoding="utf-8") if target_path.exists() else ""
        )
    except OSError:
        return ""
    return "".join(
        difflib.unified_diff(
            current.splitlines(keepends=True),
            result.content.splitlines(keepends=True),
            fromfile=f"{result.target} (current)",
            tofile=f"{result.target} (managed)",
        )
    )


def _diff(path: str) -> None:
    """Print what applying each managed file would do, with a unified diff.

    Writes nothing. Exits ``2`` when a target is refused or the pack cannot
    render. The command exits ``0`` when changes are pending, because the
    changes are the report.
    """
    had_error, _, _ = _scan(path, show_diff=True)
    if had_error:
        raise typer.Exit(code=EXIT_USAGE)


def _check(path: str) -> None:
    """Report drift for each verified managed file and exit non-zero on any drift.

    Verifies the required baseline plus every optional target already installed
    (see :func:`check`). Writes nothing. Exits ``2`` when a target is refused or
    the pack cannot render, ``1`` when any verified target is missing, stale, or
    conflicted, ``0`` when every verified target is up to date.
    """
    had_error, drifted, had_conflict = _scan(path, only_installed_optional=True)
    if had_error:
        raise typer.Exit(code=EXIT_USAGE)
    if drifted:
        # ``refresh`` writes the scope that ``check`` verifies. It fixes drift
        # and adds no file. It refuses a hand-edited block. The user resolves a
        # conflict first.
        if had_conflict:
            print(
                "[yellow]Drift detected.[/yellow] Resolve the conflicts above, then "
                "run `protean dx refresh`."
            )
        else:
            print(
                "[yellow]Drift detected.[/yellow] Run `protean dx refresh` to update."
            )
        raise typer.Exit(code=EXIT_FAILURE)
    print("[green]Up to date.[/green]")
    raise typer.Exit(code=EXIT_OK)


def _error_line(target: str, exc: Exception) -> str:
    return f"[red]error[/red] {escape(target)}: {escape(str(exc))}"


def _managed_region(managed_file: ManagedFile) -> str:
    from protean.dx import ManagedBlock, ManagedWholeFile  # noqa: PLC0415

    if isinstance(managed_file, ManagedBlock):
        return f"the managed block {managed_file.block_id!r}"
    if isinstance(managed_file, ManagedWholeFile):
        return "the whole file"
    keys = ", ".join(
        repr(".".join((*managed_file.path, key))) for key in managed_file.managed_keys
    )
    plural = "keys" if len(managed_file.managed_keys) > 1 else "key"
    return f"the managed {plural} {keys}"


def _outside_region(managed_file: ManagedFile) -> str:
    """Return where an edit outside the managed region sits, by merge mode.

    A whole-file target has no region outside itself. It reports an outside
    edit only when its state row holds a file hash that differs from its slice
    hash. The label then names the file.
    """
    from protean.dx import ManagedBlock, ManagedWholeFile  # noqa: PLC0415

    if isinstance(managed_file, ManagedBlock):
        return "around the block"
    if isinstance(managed_file, ManagedWholeFile):
        return "outside the file"
    return "outside the managed keys"


def _applied_line(result: ApplyResult, managed_file: ManagedFile) -> str:
    """Render one target's outcome after an apply, in the past tense."""
    from protean.dx import ApplyStatus  # noqa: PLC0415

    messages = {
        ApplyStatus.CREATE: f"[green]created[/green] {escape(result.target)}",
        ApplyStatus.UPDATE: f"[green]updated[/green] {escape(result.target)}",
        ApplyStatus.NO_CHANGE: (
            f"[green]ok[/green] {escape(result.target)} is already up to date"
        ),
    }
    line = messages[result.status]
    if result.outside_modified:
        line += f" (your edits {_outside_region(managed_file)} were kept)"
    return line


def _pending_line(result: ApplyResult, managed_file: ManagedFile) -> str:
    """Render one target's status for ``diff``/``check``, describing the change."""
    from protean.dx import ApplyStatus  # noqa: PLC0415

    target = escape(result.target)
    messages = {
        ApplyStatus.CREATE: f"[cyan]create[/cyan] {target} is not installed yet",
        ApplyStatus.UPDATE: (
            f"[yellow]update[/yellow] {target}: {_managed_region(managed_file)} "
            "is stale"
        ),
        ApplyStatus.NO_CHANGE: f"[green]ok[/green] {target} is up to date",
        ApplyStatus.CONFLICT: (
            f"[red]conflict[/red] {target}: "
            f"{_managed_region(managed_file)} was edited by hand"
        ),
    }
    line = messages[result.status]
    if result.outside_modified and result.status is ApplyStatus.NO_CHANGE:
        line += f" (edited {_outside_region(managed_file)})"
    return line


def _conflict_hint(managed_file: ManagedFile) -> str:
    """Return the hint for a region edited by hand, whose write was refused."""
    return (
        f"{_managed_region(managed_file)} was edited by hand; "
        "resolve the edit and re-run"
    )
