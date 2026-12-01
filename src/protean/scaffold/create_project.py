"""Callable core of ``protean new``, which the CLI, the MCP server and tests run."""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from pathlib import Path

import protean
from protean.adapters.database.schema_migrator import write_migrations_folder
from protean.scaffold.manifest import write_manifest

__all__ = ["create_project"]

# Windows rejects these characters in a path segment. The ``\s`` class adds
# spaces, tabs and newlines. Windows also reserves device names (``CON``, ``NUL``) and
# rejects a trailing dot. The filesystem refuses those, so this pattern checks
# characters only.
_FORBIDDEN_NAME_CHARACTERS = re.compile(r'[<>:"/\\|?*\s]')

# A SQLAlchemy provider serves these ``database`` answers, so their projects get
# a ``migrations/`` folder.
_MIGRATION_DATABASES = frozenset({"postgresql", "sqlite", "mssql"})


def _is_valid_project_name(project_name: object) -> bool:
    """Return whether *project_name* is one directory segment with no forbidden character."""
    # The MCP ``scaffold`` tool passes any decoded JSON value, so a non-string can
    # arrive despite the ``str`` hint on ``create_project``.
    if not isinstance(project_name, str):
        return False
    # ``.`` or ``..`` would point the ``force`` clear at the output folder or its
    # parent.
    if not project_name or project_name in {".", ".."}:
        return False
    return not _FORBIDDEN_NAME_CHARACTERS.search(project_name)


def _clear_directory_contents(dir_path: str) -> None:
    """Remove everything inside *dir_path* and keep the directory.

    A symlink is unlinked, so the file or folder it points at stays.
    """
    for item in os.listdir(dir_path):
        item_path = os.path.join(dir_path, item)
        if os.path.isfile(item_path) or os.path.islink(item_path):
            os.unlink(item_path)
        elif os.path.isdir(item_path):
            shutil.rmtree(item_path)


def _relative_file_paths(root: str) -> list[str]:
    """Return every file and empty folder under *root* as sorted relative POSIX paths.

    Hidden files such as ``.gitignore`` are included. An empty folder, such as
    ``migrations/versions``, ends in ``/``. Relative POSIX paths keep the list the
    same on every operating system and for every location of *root*.
    """
    root_path = Path(root)
    return sorted(
        path.relative_to(root_path).as_posix() + ("/" if path.is_dir() else "")
        for path in root_path.rglob("*")
        if path.is_file() or (path.is_dir() and not any(path.iterdir()))
    )


def _validated_target(project_name: str, output_folder: str) -> str:
    """Return the project directory path after checking the name and the output folder.

    Raises:
        ValueError: The name is invalid, or the target resolves outside
            *output_folder*.
        FileNotFoundError: *output_folder* does not exist.
    """
    if not _is_valid_project_name(project_name):
        raise ValueError("Invalid project name")

    if not os.path.isdir(output_folder):
        raise FileNotFoundError(f'Output folder "{output_folder}" does not exist')

    project_directory = os.path.join(output_folder, project_name)

    # A valid name is one segment, so only a symlink at the target can resolve
    # it outside the output folder. ``os.path``, ``shutil`` and copier follow
    # symlinks. An earlier run or another user can leave a symlink at the target.
    # The force clear would then delete at the symlink's destination, and the
    # render would write there. The check
    # runs before anything is cleared or written.
    if Path(project_directory).resolve().parent != Path(output_folder).resolve():
        raise ValueError(
            f'Target "{project_directory}" resolves outside output folder '
            f'"{output_folder}"'
        )

    return project_directory


def _make_room_at_target(
    project_directory: str, project_name: str, force: bool
) -> None:
    """Clear a non-empty directory or a non-directory at the target when *force* is true.

    Raises:
        FileExistsError: Such a target exists and *force* is false.
    """
    # Copier renders into a directory. A file, a symlink to a file or a broken
    # symlink at the target would fail inside copier with ``NotADirectoryError``
    # instead of ``FileExistsError``. The force clear would crash on it too.
    # ``os.path.lexists`` finds a broken symlink, which ``os.path.exists``
    # misses.
    target_is_nonempty_dir = os.path.isdir(project_directory) and os.listdir(
        project_directory
    )
    target_is_non_directory = os.path.lexists(project_directory) and not os.path.isdir(
        project_directory
    )
    if target_is_nonempty_dir:
        if not force:
            raise FileExistsError(
                f'Folder "{project_name}" is not empty. Use --force to overwrite.'
            )
        _clear_directory_contents(project_directory)
    elif target_is_non_directory:
        if not force:
            raise FileExistsError(
                f'Target "{project_name}" already exists and is not a directory. '
                "Use --force to overwrite."
            )
        # For a symlink, ``os.unlink`` removes the link and never the file it
        # points at.
        os.unlink(project_directory)


def create_project(
    project_name: str,
    output_folder: str = ".",
    data: dict[str, str] | None = None,
    *,
    dry_run: bool = False,
    force: bool = False,
    defaults: bool = False,
) -> list[str]:
    """Scaffold a new Protean project and return the paths it created.

    Renders the bundled project template into ``<output_folder>/<project_name>``.
    Then writes the derived manifest (``.protean/project.json``) and the managed
    agent files of ``protean dx install``: ``AGENTS.md``, the ``CLAUDE.md`` bridge
    and ``.protean/dx-state.json``. The ``AGENTS.md`` bytes match a
    ``protean dx install`` at the same pack version. ``.mcp.json`` and the
    per-editor files are left to ``protean dx install``. A project on
    ``postgresql``, ``sqlite`` or ``mssql`` also gets the ``migrations/`` folder
    that ``protean db init`` writes, with no migration in it. The CLI runs the
    setup after generation (``uv sync``, ``git init``, pre-commit) itself.

    Args:
        project_name: Target directory name, also passed to the template as an
            answer. It must be one directory segment: a non-empty string, never
            ``.`` or ``..``, with no backslash, no whitespace and none of
            ``<>:"/|?*``.
        output_folder: Existing directory that receives the project directory.
        data: Template answers, such as ``author_name`` and ``author_email``.
            ``project_name`` is added to them.
        dry_run: Render into a temporary directory that is removed afterwards,
            and leave the target untouched, even a non-empty one. The returned
            list is the same list apply would return for the same inputs.
        force: Clear a non-empty directory or a non-directory, such as a file or
            symlink, at the target path first. The function refuses a target
            that resolves outside *output_folder* either way.
        defaults: Passed to copier, so unanswered questions take their template
            default and never prompt.

    Returns:
        Sorted project-relative POSIX paths that were created, or would be
        created under ``dry_run``. An empty folder ends in ``/``.

    Raises:
        ImportError: The optional ``copier`` dependency (the ``[scaffold]``
            extra) is not installed. Raised before any directory is cleared.
        ValueError: *project_name* fails the name rules in Args, the target
            resolves outside *output_folder* (as a symlink at the target does),
            or a required dx target has no renderer. Raised before any
            directory is cleared.
        FileNotFoundError: *output_folder* does not exist.
        FileExistsError: The target path holds a non-empty directory or a
            non-directory, and *force* is false.
        ConfigurationError: The ``migrations/`` folder cannot be written.
    """
    # ``copier`` is the optional ``[scaffold]`` extra. Importing it inside the
    # function lets ``import protean.scaffold`` succeed on a base install. The
    # import runs first, before anything at the target is cleared. The CLI turns
    # its ``ImportError`` into an install hint.
    from copier import run_copy  # noqa: PLC0415

    # These imports stay inside the function to break an import cycle.
    # ``protean.dx.managed_files`` imports ``protean.scaffold.apply``, which runs
    # this package's ``__init__`` and so imports this module. A module-level
    # import here would run while ``protean.dx`` is half initialised, whenever
    # ``protean.dx`` loads first. It would then raise ``ImportError``.
    from protean.dx import apply_managed_file  # noqa: PLC0415
    from protean.dx.pack import PACK_VERSION  # noqa: PLC0415
    from protean.dx.renderers import baseline_managed_files  # noqa: PLC0415

    project_directory = _validated_target(project_name, output_folder)

    data_dict = dict(data or {})
    data_dict["project_name"] = project_name

    # Rendering the dx baseline reads the packaged pack and the diagnostics
    # registry. Here, a stripped or unreadable pack fails while the target is
    # untouched. Inside ``render_into``, it would fail after the force clear and
    # the copier render, and leave a half-scaffolded project that is not
    # dx-managed.
    baseline = baseline_managed_files(PACK_VERSION)

    def render_into(destination: str, quiet: bool = False) -> list[str]:
        """Render the template, the manifest and the dx baseline into *destination*.

        *quiet* silences copier's ``create <path>`` log. A dry run sets it. The
        caller never sees the temporary directory of a dry run.
        """
        worker = run_copy(
            f"{protean.__path__[0]}/template",
            destination or ".",
            data=data_dict,
            unsafe=True,  # The bundled template is trusted.
            defaults=defaults,
            pretend=False,
            quiet=quiet,
        )
        # With ``defaults``, the caller's data can lack a ``database`` key. The
        # check reads the answer copier resolved instead. The arguments match a
        # ``protean db init`` run from the project root with its default
        # ``--domain`` and provider.
        if worker.answers.combined.get("database") in _MIGRATION_DATABASES:
            project_root = Path(destination or ".")
            write_migrations_folder(
                project_root / "migrations", ".", "default", project_root=project_root
            )
        # The manifest is the first writer to create ``.protean/``. It is written
        # before the dx files, so the state file and ``CLAUDE.md`` are not
        # captured as manifest entries. ``baseline_managed_files`` returns the
        # ``REQUIRED_TARGETS`` baseline that ``protean dx check`` requires. A
        # target added to that baseline is written here too, so a fresh project
        # passes its own check.
        write_manifest(destination or ".")
        dest = Path(destination or ".")
        for managed_file in baseline:
            apply_managed_file(dest, managed_file)
        return _relative_file_paths(destination or ".")

    if dry_run:
        # A preview never clears the target and never raises on a non-empty one,
        # so it skips ``_make_room_at_target``.
        with tempfile.TemporaryDirectory() as temp_dir:
            return render_into(temp_dir, quiet=True)

    _make_room_at_target(project_directory, project_name, force)
    return render_into(project_directory)
