"""CLI commands that generate and preview architecture documentation."""

from __future__ import annotations

import contextlib
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Annotated, Any

import typer
from rich import print
from rich.markup import escape

import protean
from protean.cli._ir_utils import load_domain_ir, load_ir_file
from protean.cli.result import EXIT_FAILURE, EXIT_OK
from protean.ir.generators.base import mermaid_fence

app = typer.Typer(no_args_is_help=True)


@app.callback()
def callback() -> None:
    """Generate and preview architecture documentation."""


@app.command()
def preview() -> None:
    """Run the mkdocs live preview server."""
    with contextlib.suppress(KeyboardInterrupt):
        subprocess.call(
            [
                sys.executable,
                "-m",
                "mkdocs",
                "serve",
                "--livereload",
                "--dev-addr=0.0.0.0:8000",
            ]
        )


_VALID_TYPES = (
    "clusters",
    "events",
    "handlers",
    "catalog",
    "event-model",
    "llms",
    "agents",
    "all",
)


@app.command()
def generate(
    domain: Annotated[
        str,
        typer.Option(
            "--domain",
            "-d",
            help="Path to the domain module (e.g. 'my_app.domain')",
        ),
    ] = "",
    ir: Annotated[
        str,
        typer.Option(
            "--ir",
            help="Path to an IR JSON file",
        ),
    ] = "",
    type: Annotated[
        str,
        typer.Option(
            "--type",
            "-t",
            help=(
                "Generator type: clusters, events, handlers, catalog, "
                "event-model, llms, agents, or all (default)"
            ),
        ),
    ] = "all",
    format: Annotated[
        str,
        typer.Option(
            "--format",
            "-f",
            help="Output format: 'markdown' (fenced code blocks) or 'mermaid' (raw diagrams)",
        ),
    ] = "markdown",
    output: Annotated[
        str,
        typer.Option(
            "--output",
            "-o",
            help="Write output to file instead of stdout",
        ),
    ] = "",
    cluster: Annotated[
        str,
        typer.Option(
            "--cluster",
            help="Filter to a specific cluster FQN (for --type=clusters or --type=all)",
        ),
    ] = "",
    annotations: Annotated[
        str,
        typer.Option(
            "--annotations",
            help=(
                "Path to an annotations TOML file (for --type=event-model). "
                "Defaults to .protean/annotations.toml when present."
            ),
        ),
    ] = "",
    check: Annotated[
        bool,
        typer.Option(
            "--check",
            help=(
                "For --type=llms: compare a committed snapshot against a fresh "
                "render, write nothing, and exit non-zero on drift."
            ),
        ),
    ] = False,
) -> None:
    """Generate architecture documentation from a Protean domain or IR file."""
    # With no source, ``llms`` emits the framework layer alone. ``agents``
    # builds its pack from the diagnostics registry and needs no source.
    if not domain and not ir and type not in ("llms", "agents"):
        print("[red]Error:[/red] provide either --domain or --ir")
        raise typer.Abort()

    if domain and ir:
        print("[red]Error:[/red] --domain and --ir are mutually exclusive")
        raise typer.Abort()

    _validate_generate_args(type, format, cluster, annotations, check)

    # ``[tool.protean.docs].domain_snapshot`` is an opt-in docs setting. It
    # supplies the domain and the output path, so ``--type=llms`` and
    # ``--check`` run with no repeated flags. An explicit ``--domain`` or
    # ``--output`` takes precedence over the setting. A configured value is relative to the config
    # file that declares it. A flag is relative to the current directory.
    snapshot = _load_domain_snapshot_config() if type == "llms" else None
    source_domain = domain or (snapshot["domain"] if snapshot else "")
    target_path = output or (snapshot["path"] if snapshot else "")

    # ``agents`` reads only the diagnostics registry, so the IR load skips it.
    # A broken ``--domain`` or ``--ir`` would otherwise abort the command before
    # the pack is printed. ``llms`` loads a source when one is given, for the
    # project overlay.
    ir_data = _load_source_ir(type, ir, source_domain)

    # The annotations load before any generation or file write, so a malformed
    # file aborts the command with no partial output.
    annotations_map = _resolve_annotations(type, annotations)

    content = _generate_output(
        ir_data,
        doc_type=type,
        output_format=format,
        cluster_fqn=cluster,
        annotations=annotations_map,
    )

    _emit_generated(content, target_path, check)


def _validate_generate_args(
    type: str, format: str, cluster: str, annotations: str, check: bool
) -> None:
    """Abort with a message when the ``docs generate`` options do not fit together."""
    if type not in _VALID_TYPES:
        print(
            f"[red]Error:[/red] invalid --type: {type!r}. "
            f"Choose from: {', '.join(_VALID_TYPES)}"
        )
        raise typer.Abort()

    if format not in ("markdown", "mermaid"):
        print(
            f"[red]Error:[/red] invalid --format: {format!r}. "
            "Choose 'markdown' or 'mermaid'"
        )
        raise typer.Abort()

    if cluster and type not in ("clusters", "all"):
        print(
            "[red]Error:[/red] --cluster can only be used with --type=clusters or --type=all"
        )
        raise typer.Abort()

    if annotations and type != "event-model":
        print(
            "[red]Error:[/red] --annotations can only be used with --type=event-model"
        )
        raise typer.Abort()

    if check and type != "llms":
        print("[red]Error:[/red] --check can only be used with --type=llms")
        raise typer.Abort()

    if format == "mermaid" and type in ("catalog", "llms", "agents"):
        _reason = {
            "catalog": "catalog outputs Markdown tables, not Mermaid diagrams",
            "llms": "llms outputs a Markdown context pack, not Mermaid diagrams",
            "agents": "agents outputs a Markdown constraint pack, not Mermaid diagrams",
        }[type]
        print(
            f"[red]Error:[/red] --format=mermaid is not supported for --type={type} "
            f"({_reason})"
        )
        raise typer.Abort()


def _load_source_ir(type: str, ir: str, source_domain: str) -> dict[str, Any] | None:
    """Load the IR the doc type needs, or return ``None`` when it needs none."""
    if type == "agents":
        return None
    if ir:
        return load_ir_file(ir)
    if source_domain:
        return load_domain_ir(source_domain)
    return None


def _emit_generated(content: str, target_path: str, check: bool) -> None:
    """Check the snapshot, or write ``content`` to a file or stdout.

    With ``check`` set, the function writes nothing. It aborts when
    ``target_path`` is empty. Otherwise ``_check_snapshot`` exits with
    ``EXIT_OK`` on a match and ``EXIT_FAILURE`` on drift. Without ``check``, the
    function writes ``content`` to ``target_path``, or to stdout when
    ``target_path`` is empty.
    """
    if check:
        if not target_path:
            print(
                "[red]Error:[/red] --check needs a snapshot path: set "
                "[tool.protean.docs].domain_snapshot or pass --output"
            )
            raise typer.Abort()
        _check_snapshot(target_path, content)

    if target_path:
        _write_output(target_path, content)
        print(f"[green]Documentation written to {target_path}[/green]")
    else:
        typer.echo(content)


_ANNOTATIONS_FILENAME = "annotations.toml"
_DEFAULT_ANNOTATIONS_PATH = Path(".protean") / _ANNOTATIONS_FILENAME


def _resolve_annotations(doc_type: str, annotations_option: str) -> dict[str, Any]:
    """Return the annotations for this run, or an empty mapping.

    Only ``--type=event-model`` reads annotations. An explicit
    ``--annotations`` path must exist. Without the option, the function reads
    ``.protean/annotations.toml`` if the file exists. A missing default file is
    skipped with no message.

    Aborts the command with a message that names the file. The causes are a
    missing explicit path, a file that does not parse and an entry with an
    invalid shape.
    """
    if doc_type != "event-model":
        return {}

    if annotations_option:
        path = Path(annotations_option)
        if not path.exists():
            print(f"[red]Error:[/red] annotations file not found: {annotations_option}")
            raise typer.Abort()
    else:
        path = _DEFAULT_ANNOTATIONS_PATH
        if not path.exists():
            return {}

    try:
        return _load_annotations(path)
    except ValueError as exc:
        print(f"[red]Error:[/red] {exc}")
        raise typer.Abort() from exc


def _load_annotations(path: Path) -> dict[str, Any]:
    """Parse and validate an annotations TOML file.

    Returns:
        A mapping of element FQN to its entry: ``{"note": str}`` with an
        optional ``"owner": str``.

    Raises:
        ValueError: The file is unreadable, not valid UTF-8 or not valid TOML.
            The ``annotations`` key is not a table. An entry is not a table
            with a non-empty string ``note``. An entry's ``owner`` is not a
            string. The message names ``path``.
    """
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ValueError(f"Could not read {path}: {exc}") from exc

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{path} is not valid UTF-8: {exc}") from exc

    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"Invalid TOML in {path}: {exc}") from exc

    raw_annotations = data.get("annotations", {})
    if not isinstance(raw_annotations, dict):
        raise ValueError(f"'annotations' in {path} must be a table")

    result: dict[str, Any] = {}
    for fqn, entry in raw_annotations.items():
        if not isinstance(entry, dict):
            raise ValueError(
                f"Annotation for {fqn!r} in {path} must be a table with a string 'note'"
            )
        note = entry.get("note")
        if not isinstance(note, str) or not note.strip():
            raise ValueError(
                f"Annotation for {fqn!r} in {path} must have a non-empty string 'note'"
            )
        validated: dict[str, Any] = {"note": note}
        if "owner" in entry:
            owner = entry["owner"]
            if not isinstance(owner, str):
                raise ValueError(f"'owner' for {fqn!r} in {path} must be a string")
            validated["owner"] = owner
        result[fqn] = validated

    return result


def _generate_output(
    ir_data: dict[str, Any] | None,
    *,
    doc_type: str,
    output_format: str,
    cluster_fqn: str,
    annotations: dict[str, Any] | None = None,
) -> str:
    """Run the generators for ``doc_type`` and join their output.

    ``ir_data`` is always ``None`` for ``agents``, which reads only the
    diagnostics registry. For ``llms`` it is ``None`` only when no source was
    given. Every other type requires a source, so ``ir_data`` is a dict for
    those types.
    """
    sections: list[str] = []

    # ``llms`` and ``agents`` stay out of the ``all`` bundle. Each is a separate
    # pack, and ``agents`` needs no IR.
    if doc_type == "llms":
        return _generate_llms(ir_data)

    if doc_type == "agents":
        return _generate_agents()

    # The source check in ``generate`` makes ``ir_data`` a dict for every
    # remaining type.
    assert ir_data is not None

    if doc_type in ("clusters", "all"):
        sections.append(_generate_clusters(ir_data, output_format, cluster_fqn))

    if doc_type in ("events", "all"):
        sections.append(_generate_events(ir_data, output_format))

    if doc_type in ("handlers", "all"):
        sections.append(_generate_handlers(ir_data, output_format))

    if doc_type in ("catalog", "all"):
        sections.append(_generate_catalog(ir_data))

    # ``event-model`` stays out of the ``all`` bundle. It is a separate
    # slice-timeline view.
    if doc_type == "event-model":
        sections.append(
            _generate_event_model(ir_data, output_format, annotations or {})
        )

    return "\n\n".join(sections)


def _generate_clusters(
    ir_data: dict[str, Any],
    output_format: str,
    cluster_fqn: str,
) -> str:
    from protean.ir.generators.clusters import generate_cluster_diagram  # noqa: PLC0415

    if cluster_fqn:
        raw = generate_cluster_diagram(ir_data, cluster_fqn=cluster_fqn)
        if output_format == "mermaid":
            return raw
        return mermaid_fence(raw, title="Aggregate Cluster")

    clusters = ir_data.get("clusters", {})

    if output_format == "mermaid":
        # Mermaid allows one top-level ``classDiagram``, so raw output combines
        # every cluster into one diagram.
        return generate_cluster_diagram(ir_data)

    # One fenced diagram per cluster keeps each Markdown diagram readable.
    if not clusters:
        raw = generate_cluster_diagram(ir_data)
        return mermaid_fence(raw, title="Aggregate Clusters")

    parts: list[str] = []
    for cfqn in sorted(clusters):
        raw = generate_cluster_diagram(ir_data, cluster_fqn=cfqn)
        cluster_name = cfqn.rsplit(".", 1)[-1] if "." in cfqn else cfqn
        parts.append(mermaid_fence(raw, title=f"Cluster: {cluster_name}"))

    return "\n\n".join(parts)


def _generate_events(ir_data: dict[str, Any], output_format: str) -> str:
    """Return the event flow diagrams in ``output_format``.

    Markdown output has one linear diagram per cluster and a separate
    downstream consumers diagram. Mermaid output stays one combined diagram for
    backward compatibility.
    """
    from protean.ir.generators.events import (  # noqa: PLC0415
        generate_cluster_event_flow,
        generate_downstream_consumers_diagram,
        generate_event_flow_diagram,
    )

    if output_format == "mermaid":
        return generate_event_flow_diagram(ir_data)

    clusters = ir_data.get("clusters", {})
    parts: list[str] = []

    for cfqn in sorted(clusters):
        raw = generate_cluster_event_flow(ir_data, cfqn)
        if raw != "flowchart TD":
            name = cfqn.rsplit(".", 1)[-1] if "." in cfqn else cfqn
            parts.append(mermaid_fence(raw, title=f"Event Flow: {name}"))

    downstream = generate_downstream_consumers_diagram(ir_data)
    if downstream != "flowchart LR":
        parts.append(mermaid_fence(downstream, title="Downstream Consumers"))

    return "\n\n".join(parts) or mermaid_fence("flowchart LR", title="Event Flows")


def _generate_handlers(ir_data: dict[str, Any], output_format: str) -> str:
    """Return the handler wiring diagrams in ``output_format``.

    Markdown output has one diagram per handler category. Mermaid output stays
    one combined diagram for backward compatibility.
    """
    from protean.ir.generators.handlers import (  # noqa: PLC0415
        generate_event_handler_diagram,
        generate_handler_wiring_diagram,
        generate_process_manager_diagram,
        generate_subscriber_diagram,
    )

    if output_format == "mermaid":
        return generate_handler_wiring_diagram(ir_data)

    sections = _command_handler_sections(ir_data)

    for title, gen in [
        ("Event Handlers", generate_event_handler_diagram),
        ("Process Managers", generate_process_manager_diagram),
        ("Subscribers", generate_subscriber_diagram),
    ]:
        raw = gen(ir_data)
        if raw != "flowchart TD":
            sections.append(mermaid_fence(raw, title=title))

    sections += _projector_sections(ir_data)

    return "\n\n".join(sections) or mermaid_fence(
        "flowchart TD", title="Handler Wiring"
    )


def _command_handler_sections(ir_data: dict[str, Any]) -> list[str]:
    """Return one fenced command-handler diagram per aggregate cluster that has any."""
    from protean.ir.generators.handlers import (  # noqa: PLC0415
        generate_cluster_command_handler_diagram,
    )

    sections: list[str] = []
    clusters = ir_data.get("clusters", {})
    for cfqn in sorted(clusters):
        raw = generate_cluster_command_handler_diagram(ir_data, cfqn)
        if raw != "flowchart LR":
            name = cfqn.rsplit(".", 1)[-1] if "." in cfqn else cfqn
            sections.append(mermaid_fence(raw, title=f"Command Handlers: {name}"))
    return sections


def _projector_sections(ir_data: dict[str, Any]) -> list[str]:
    """Return one fenced projector diagram per projection that has any."""
    from protean.ir.generators.handlers import (  # noqa: PLC0415
        generate_single_projector_diagram,
    )

    sections: list[str] = []
    projections = ir_data.get("projections", {})
    for pfqn in sorted(projections):
        raw = generate_single_projector_diagram(ir_data, pfqn)
        if raw != "flowchart LR":
            name = pfqn.rsplit(".", 1)[-1] if "." in pfqn else pfqn
            sections.append(mermaid_fence(raw, title=f"Projector: {name}"))
    return sections


def _generate_event_model(
    ir_data: dict[str, Any],
    output_format: str,
    annotations: dict[str, Any],
) -> str:
    """Return the EventModeling slice timeline in ``output_format``.

    In Markdown each aggregate slice becomes a ``## Event Model: <Aggregate>``
    section. The section shows the slice's structural Given-When-Then first.
    Any human notes keyed to the slice's elements follow, then the diagram.
    Mermaid output is one combined ``flowchart LR`` timeline of all slices. A
    raw flowchart cannot hold the Given-When-Then or the notes, so Mermaid
    output leaves them out.

    Both formats end with an "Unmatched annotations" report. The report lists
    each annotation whose FQN matches no drawn element. An empty ``annotations``
    mapping adds nothing. The output then matches the output without
    annotations byte for byte.
    """
    from protean.ir.generators.event_model import (  # noqa: PLC0415
        generate_event_model_sections,
        generate_event_model_timeline,
        render_unmatched_annotations,
        unmatched_annotations,
    )

    unmatched = render_unmatched_annotations(
        unmatched_annotations(ir_data, annotations)
    )

    if output_format == "mermaid":
        diagram = generate_event_model_timeline(ir_data)
        return f"{diagram}\n\n{unmatched}" if unmatched else diagram

    parts: list[str] = []

    # One call builds the consumer indexes once for the whole model. A call per
    # slice would rebuild them for each slice.
    for section in generate_event_model_sections(ir_data, annotations):
        cfqn = section.cluster_fqn
        name = cfqn.rsplit(".", 1)[-1] if "." in cfqn else cfqn
        # A section exists only for an existing cluster. Its Given-When-Then
        # block is never empty.
        block = [f"## Event Model: {name}", section.gwt]
        if section.notes:
            block.append(section.notes)
        block.append(mermaid_fence(section.diagram))
        parts.append("\n\n".join(block))

    body = "\n\n".join(parts) or mermaid_fence("flowchart LR", title="Event Model")
    return f"{body}\n\n{unmatched}" if unmatched else body


def _generate_catalog(ir_data: dict[str, Any]) -> str:
    """Return the event and command catalog as Markdown."""
    from protean.ir.generators.catalog import generate_catalog  # noqa: PLC0415

    return generate_catalog(ir_data)


def _generate_llms(ir_data: dict[str, Any] | None) -> str:
    """Return the ``llms.txt`` context pack, stamped with the installed Protean version.

    With an IR from ``--domain`` or ``--ir``, the pack ends with the project
    overlay. With ``ir_data`` set to ``None``, the pack holds the framework
    layer alone.
    """
    from protean.ir.generators.llms import generate_llms_txt  # noqa: PLC0415

    return generate_llms_txt(ir_data, version=protean.__version__)


def _generate_agents() -> str:
    """Return the ``AGENTS.md`` negative-constraint pack, stamped with the installed Protean version.

    The pack comes from the diagnostics registry alone. A ``--domain`` or
    ``--ir`` source has no effect on it.
    """
    from protean.ir.generators.agents import generate_agents_md  # noqa: PLC0415

    return generate_agents_md(version=protean.__version__)


def _write_output(path: str, content: str) -> None:
    """Write ``content`` to ``path`` as UTF-8, creating parent directories.

    ``newline=""`` turns newline translation off, so the file holds the
    rendered bytes. A line feed stays a line feed on Windows. The ``--check``
    comparison is byte-exact. With translation on, a generate-then-check round
    trip would report drift on Windows alone.
    """
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(content, encoding="utf-8", newline="")


def _check_snapshot(path: str, fresh_content: str) -> None:
    """Exit ``EXIT_OK`` when the llms snapshot at ``path`` matches ``fresh_content``, else ``EXIT_FAILURE``.

    A missing file counts as drift. The function writes nothing. The exit codes
    follow ``black --check`` and ``protean dx check``. ``_write_output`` writes
    the same UTF-8 bytes. An unchanged snapshot from ``generate`` matches.
    """
    committed = Path(path)
    fresh_bytes = fresh_content.encode("utf-8")
    if not committed.exists():
        print(
            f"[yellow]Snapshot drift:[/yellow] {path} does not exist. Run "
            "`protean docs generate --type=llms` to create it."
        )
        raise typer.Exit(code=EXIT_FAILURE)
    if committed.read_bytes() != fresh_bytes:
        print(
            f"[yellow]Snapshot drift:[/yellow] {path} is out of date. Run "
            "`protean docs generate --type=llms` to refresh it."
        )
        raise typer.Exit(code=EXIT_FAILURE)
    print(f"[green]{path} is up to date.[/green]")
    raise typer.Exit(code=EXIT_OK)


# The config files docs tooling reads, in the same precedence order
# ``Config2.load_from_path`` uses.
_DOCS_CONFIG_FILENAMES = (".domain.toml", "domain.toml", "pyproject.toml")


def _find_docs_config_file() -> Path | None:
    """Return the config file that holds the docs settings, or ``None``.

    In each directory the search takes the first of ``.domain.toml``, ``domain.toml`` and
    ``pyproject.toml`` that exists. ``Config2.load_from_path`` uses the same
    file names and walk, starting at the domain's root path. The docs key must
    be readable before any domain loads, so this walk starts at the current
    directory. The key belongs in a config file in the directory the command
    runs from, or in one of its two parents.
    """
    current = Path.cwd()
    for directory in (current, *list(current.parents)[:2]):
        for name in _DOCS_CONFIG_FILENAMES:
            candidate = directory / name
            if candidate.is_file():
                return candidate
    return None


def _load_domain_snapshot_config() -> dict[str, str] | None:
    """Return the opt-in ``domain_snapshot`` docs setting, or ``None``.

    The setting is ``{"path": ..., "domain": ...}``. The function returns
    ``None`` when no config file exists or the key is absent. A
    ``pyproject.toml`` holds the key under ``[tool.protean.docs]``. A
    ``domain.toml`` or ``.domain.toml`` holds it under ``[docs]``.

    Both values are relative to the directory of the file that declares them.
    ``path = "llms.txt"`` names the same snapshot from the project root or a
    subdirectory.

    Raises:
        typer.Abort: When the config file cannot be read or parsed, or when the
            key is not a table with a non-empty string ``path`` and a non-empty
            string ``domain``. The message names the file.
    """
    config_path = _find_docs_config_file()
    if config_path is None:
        return None

    try:
        data = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        # With no flags, no other code loads this file. If the function ignored
        # the error, the pack would lack the project overlay and show no warning.
        print(f"[red]Error:[/red] could not read {config_path}: {exc}")
        raise typer.Abort() from exc

    section_label, docs_section = _docs_section(config_path, data)
    if not isinstance(docs_section, dict):
        return None
    snapshot = docs_section.get("domain_snapshot")
    if snapshot is None:
        return None
    return _resolve_snapshot(snapshot, section_label, config_path)


def _docs_section(config_path: Path, data: dict[str, Any]) -> tuple[str, object]:
    """Return the label and contents of the docs table in a parsed config file.

    The contents are ``None`` when a ``pyproject.toml`` has a non-table value
    on the way to ``[tool.protean.docs]``.
    """
    if config_path.name != "pyproject.toml":
        return "[docs]", data.get("docs", {})
    section: object = data
    for level in ("tool", "protean", "docs"):
        if not isinstance(section, dict):
            return "[tool.protean.docs]", None
        section = section.get(level, {})
    return "[tool.protean.docs]", section


def _resolve_snapshot(
    snapshot: object, section_label: str, config_path: Path
) -> dict[str, str]:
    """Validate the ``domain_snapshot`` value and resolve it against its file.

    Raises:
        typer.Abort: When the value is not a table with a non-empty string
            ``path`` and a non-empty string ``domain``.
    """
    if not isinstance(snapshot, dict):
        print(
            f"[red]Error:[/red] {escape(section_label)}.domain_snapshot in "
            f"{config_path} must be a table with a 'path' and a 'domain'"
        )
        raise typer.Abort()

    path = snapshot.get("path")
    snapshot_domain = snapshot.get("domain")
    if not isinstance(path, str) or not path.strip():
        print(
            f"[red]Error:[/red] domain_snapshot in {config_path} needs a "
            "non-empty string 'path'"
        )
        raise typer.Abort()
    if not isinstance(snapshot_domain, str) or not snapshot_domain.strip():
        print(
            f"[red]Error:[/red] domain_snapshot in {config_path} needs a "
            "non-empty string 'domain'"
        )
        raise typer.Abort()

    base = config_path.parent
    return {"path": str(base / path), "domain": str(base / snapshot_domain)}
