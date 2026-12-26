"""The ``protean new`` command, which creates a Protean project."""

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.markup import escape

from protean.cli._helpers import CTX_LOG_CONFIGURED, abort_for_missing_dependency
from protean.scaffold.create_project import create_project

console = Console()


def run_project_setup(project_directory: str) -> None:
    """Install dependencies, initialize git and install pre-commit hooks in a new project.

    On success, makes the activation scripts executable and prints the next
    steps and quick-start commands. A missing ``uv`` or a failed setup command
    prints a message and leaves the rest of the setup to the user.
    """
    console.print("\n🚀 Setting up your Protean project...", style="bold green")

    original_dir = os.getcwd()
    os.chdir(project_directory)

    try:
        uv_path = shutil.which("uv")
        if not uv_path:
            console.print(
                "  uv not found. Install it from https://docs.astral.sh/uv/",
                style="yellow",
            )
            return

        _install_dependencies(uv_path)
        _init_git()
        _install_pre_commit()

        console.print("\n✅ Project setup complete!", style="bold green")

        _print_next_steps(project_directory)
        _print_quick_start()

    except subprocess.CalledProcessError as e:
        console.print(f"\n⚠️  Setup encountered an error: {e}", style="bold red")
        console.print("You can complete the setup manually.", style="yellow")
    finally:
        # A process cannot change its parent shell's directory, so the printed
        # next steps tell the user to ``cd`` into the project.
        os.chdir(original_dir)


def _install_dependencies(uv_path: str) -> None:
    """Run ``uv sync``, which creates ``.venv`` and installs every extra and group."""
    console.print("📚 Installing dependencies with uv...", style="cyan")
    subprocess.run(
        [uv_path, "sync", "--all-extras", "--all-groups"],
        check=True,
    )


def _init_git() -> None:
    """Initialize a git repository and stage every file.

    Runs before the pre-commit install, which needs a repository.
    """
    console.print("📝 Initializing Git repository...", style="cyan")
    subprocess.run(["git", "init"], check=True, capture_output=True)
    subprocess.run(["git", "add", "."], check=True, capture_output=True)


def _install_pre_commit() -> None:
    """Install the pre-commit hooks with the project's own ``pre-commit``, if present."""
    console.print("🔧 Installing pre-commit hooks...", style="cyan")
    pre_commit_path = (
        os.path.join(".venv", "bin", "pre-commit")
        if os.name != "nt"
        else os.path.join(".venv", "Scripts", "pre-commit")
    )
    if os.path.exists(pre_commit_path):
        subprocess.run([pre_commit_path, "install"], check=True)
    else:
        console.print(
            "  Pre-commit not found, skipping hook installation", style="yellow"
        )


def _activation_command() -> str:
    """Return the command that activates ``.venv`` for this OS and ``SHELL``."""
    shell = os.environ.get("SHELL", "").lower()
    if os.name == "nt":
        return ".venv\\Scripts\\activate"
    if "fish" in shell:
        return "source .venv/bin/activate.fish"
    if "csh" in shell or "tcsh" in shell:
        return "source .venv/bin/activate.csh"
    return "source .venv/bin/activate"


def _print_next_steps(project_directory: str) -> None:
    """Print how to enter the project, activate it, and start working."""
    activate_cmd = _activation_command()
    console.print("\nTo start working on your project:", style="yellow")
    console.print(f"  cd {project_directory}", style="bold")
    console.print(f"  {activate_cmd}", style="bold")
    console.print("\nThen you can start developing with:", style="yellow")
    console.print("  protean shell", style="bold")
    console.print("  protean test", style="bold")


def _print_quick_start() -> None:
    """Print the quick-start block for the template's activation scripts.

    Makes the POSIX scripts executable and names the one for this platform and
    shell. Prints the heading and the "This will:" lines even when the template
    has no scripts.
    """
    # The paths are relative because ``run_project_setup`` has changed into
    # the project directory.
    activate_sh = "scripts/activate.sh"
    activate_bat = "scripts/activate.bat"
    activate_fish = "scripts/activate.fish"

    if os.path.exists(activate_sh):
        os.chmod(activate_sh, 0o755)
    if os.path.exists(activate_fish):
        os.chmod(activate_fish, 0o755)

    shell = os.environ.get("SHELL", "")

    console.print("\n💡 Quick Start:", style="cyan bold")
    if os.name == "nt" and os.path.exists(activate_bat):
        console.print(f"  {activate_bat}", style="bold green")
    elif "fish" in shell and os.path.exists(activate_fish):
        console.print(f"  source {activate_fish}", style="bold green")
    elif os.path.exists(activate_sh):
        console.print(f"  source {activate_sh}", style="bold green")

    console.print("\nThis will:", style="yellow")
    console.print("  • Change to your project directory", style="white")
    console.print("  • Deactivate any current virtual environment", style="white")
    console.print("  • Activate your project's virtual environment", style="white")


def _run_from_model(
    project_name: str,
    output_folder: str,
    model_file: str,
    force: bool,
    log_already_configured: bool = False,
) -> int:
    """Build a project from a text event model, verify it, and return the exit code.

    Creates the project with the example slice off, writes the model's slice into
    it, runs ``verify`` in-process, and prints the verdict. It does not run
    ``uv sync``, ``git init``, or pre-commit. ``log_already_configured`` is
    True when the CLI's logging options have set up logging. That setup then
    stays in place.

    Returns:
        The code the ``new`` command exits with:

        - ``2`` for a bad model file (unreadable, non-UTF-8, or rejected by the
          grammar) or a create-time usage error (bad name, missing ``-o``
          folder, a non-empty target without ``--force``). No directory is
          created.
        - ``1`` when the model parses but its slice cannot be generated or
          applied, or when the project package has the same name as a module
          already imported in this process. The project directory is left in
          place and the message says so.
        - the verify code otherwise: 0 on pass, its failure code on fail.

    Raises:
        typer.Exit: When the ``[scaffold]`` extra is not installed.
    """
    # Local imports keep ``protean --help`` from loading the parser, the slice
    # generator and the IR stack on every CLI start.
    from protean.cli.result import route_logs_to_stderr  # noqa: PLC0415
    from protean.cli.verify import (  # noqa: PLC0415
        _render_check_detail,
        _render_pytest_tail,
        run_verify,
    )
    from protean.scaffold.add_plan import (  # noqa: PLC0415
        AddPlanError,
        _resolve_project,
    )
    from protean.scaffold.apply import ApplyError, apply_plan  # noqa: PLC0415
    from protean.scaffold.model_parser import (  # noqa: PLC0415
        ModelParseError,
        parse_model,
    )
    from protean.scaffold.slice_generator import (  # noqa: PLC0415
        SliceFragment,
        SliceGeneratorError,
        generate_slice_plan,
    )

    # The model is read and parsed before anything is written. A bad file then
    # leaves no directory behind. A non-UTF-8 file raises ``UnicodeDecodeError``,
    # a ``ValueError`` subclass, so the handler names it beside ``OSError``.
    try:
        model_text = Path(model_file).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        typer.echo(f"Error: could not read model file {model_file!r}: {exc}")
        return 2
    try:
        fragment_mapping = parse_model(model_text)
    except ModelParseError as exc:
        # ``ModelParseError`` reads as "line N: <message>", so the error carries
        # the line number.
        typer.echo(f"Error: {exc}")
        return 2

    # ``apply_plan`` only creates files. With the example slice off, none of
    # its targets exist yet. ``create_project`` checks the name, the output
    # folder and the target before it writes anything. A caught failure
    # therefore leaves no directory behind.
    try:
        create_project(
            project_name,
            output_folder,
            {"include_example": "false"},
            force=force,
            defaults=True,
        )
    except ImportError as exc:
        abort_for_missing_dependency("scaffold", "'protean new --from-model'", exc)
    except (ValueError, FileNotFoundError, FileExistsError) as exc:
        typer.echo(f"Error: {exc}")
        return 2

    project_directory = os.path.join(output_folder, project_name)

    # The parser does not check a command's or event's fields against the
    # aggregate. The generator does, and can reject a model that parses.
    # Nothing rolls the project back, so the error says the directory was left
    # in place.
    try:
        fragment = SliceFragment.from_mapping(fragment_mapping)
        package, domain_var = _resolve_project(project_directory)
        plan = generate_slice_plan(fragment, package, project_root=project_directory)
        apply_plan(project_directory, plan)
    except (SliceGeneratorError, AddPlanError, ApplyError) as exc:
        typer.echo(f"Error: could not build the slice from the model: {exc}")
        typer.echo(f"The project directory {project_directory!r} was left in place.")
        return 1

    # ``run_verify`` imports the generated package by its dotted name. When the
    # package name matches a module this process already imported, such as
    # ``protean``, ``json`` or ``typer``, Python returns the cached module. The
    # verdict would then describe that module. For a name the CLI itself
    # imports, a fresh process has the same clash. The user has to pick a
    # different project name.
    if package in sys.modules:
        typer.echo(
            f"Error: the project package {package!r} has the same name as a module "
            "Protean has already imported, so the new project cannot be verified "
            "in place. Use a different project name."
        )
        typer.echo(f"The project directory {project_directory!r} was left in place.")
        return 1

    # ``run_verify`` imports the generated domain. This call sends logs to
    # stderr first, so the domain's import-time logs stay off stdout.
    route_logs_to_stderr(log_already_configured=log_already_configured)
    domain_path = os.path.join(project_directory, "src", package, "domain.py")
    # ``derive_domain`` uses ``PROTEAN_DOMAIN`` when it is set and ignores the
    # path it gets. A value left in the environment would make verify report
    # on an unrelated domain. The tests stage inherits this environment, so
    # the project's own pytest run is covered too.
    previous_protean_domain = os.environ.pop("PROTEAN_DOMAIN", None)
    try:
        # A freshly built project is verified under the test environment,
        # whatever ``PROTEAN_ENV`` the caller's shell exports.
        result = run_verify(
            f"{domain_path}:{domain_var}", project_directory, env="test"
        )
    finally:
        if previous_protean_domain is not None:
            os.environ["PROTEAN_DOMAIN"] = previous_protean_domain

    verdict = "PASS" if result.exit_code == 0 else "FAIL"
    console.print(f"\n  Protean verify: [bold]{verdict}[/bold]")
    # A usage or init failure carries its reason on ``error_line`` and leaves
    # the stage detail empty. Without this line, a failed build would report
    # only "FAIL" and "init fail".
    if result.error_line:
        console.print(f"    [red]{escape(result.error_line)}[/red]")
    for stage, info in result.stages.items():
        console.print(f"    {stage:<7} {info['status']}")
    # A failure prints the check diagnostics and the pytest tail, the same
    # detail ``protean verify`` shows.
    if result.exit_code != 0:
        _render_check_detail(result.stages.get("check", {}))
        if result.stages.get("tests", {}).get("status") == "fail":
            _render_pytest_tail(result.tests_output)
    return result.exit_code


def new(
    ctx: typer.Context,
    project_name: Annotated[str, typer.Argument()],
    output_folder: Annotated[
        str, typer.Option("--output-dir", "-o", show_default=False)
    ] = ".",
    data: Annotated[
        list[str] | None, typer.Option("--data", "-d", show_default=False)
    ] = None,
    dry_run: Annotated[bool, typer.Option("--dry-run")] = False,
    force: Annotated[bool, typer.Option("--force", "-f")] = False,
    defaults: Annotated[bool, typer.Option("--defaults")] = False,
    skip_setup: Annotated[bool, typer.Option("--skip-setup")] = False,
    from_model: Annotated[
        str | None,
        typer.Option(
            "--from-model",
            show_default=False,
            help="Build the project from a text event-model file and verify it",
        ),
    ] = None,
) -> None:
    """Create a Protean project from the project template.

    Unless --skip-setup is given, the command then installs dependencies with
    uv, initializes git and installs the pre-commit hooks.

    With --from-model, builds the project from a text event-model file and
    runs protean verify on it. That path skips the setup and ignores --data,
    --dry-run and --skip-setup. It honours --force.
    """
    if from_model is not None:
        # The flag keeps a logging setup from ``--log-config``, ``--log-level``
        # or ``--log-format`` in place when this path routes logs to stderr.
        parent_obj = ctx.obj or {}
        raise typer.Exit(
            code=_run_from_model(
                project_name,
                output_folder,
                from_model,
                force,
                log_already_configured=bool(parent_obj.get(CTX_LOG_CONFIGURED)),
            )
        )

    if data is None:
        data = []

    # ``create_project`` adds ``project_name`` to the data itself.
    data_dict = {}
    for value in data:
        k, v = value.split("=", 1)
        data_dict[k] = v

    # ``create_project`` imports copier first. Without the ``[scaffold]``
    # extra, it raises ``ImportError`` before it clears any directory.
    try:
        planned = create_project(
            project_name,
            output_folder,
            data_dict,
            dry_run=dry_run,
            force=force,
            defaults=defaults,
        )
    except ImportError as exc:
        abort_for_missing_dependency("scaffold", "'protean new'", exc)

    if dry_run:
        for path in planned:
            typer.echo(path)
        return

    project_directory = os.path.join(output_folder, project_name)
    if not skip_setup:
        run_project_setup(project_directory)
