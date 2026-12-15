"""The ``protean schema`` commands, which write and show schemas and index DDL for domain elements."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

import typer
from rich import print
from rich.console import Console
from rich.syntax import Syntax

from protean.cli._ir_utils import load_domain, load_domain_ir, load_ir_file
from protean.core.index import RENDERED_INDEX_DIALECTS
from protean.exceptions import IncorrectUsageError
from protean.ir.generators.base import short_name
from protean.utils import _fully_qualified_name

app = typer.Typer(no_args_is_help=True)

_CONSOLE = Console()

# The ``--format`` value that writes every supported format into one tree.
_FORMAT_ALL = "all"


@app.callback()
def callback() -> None:
    """Generate and inspect JSON Schemas for domain elements."""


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
    output: Annotated[
        str,
        typer.Option(
            "--output",
            "-o",
            help="Output directory (default: .protean)",
        ),
    ] = ".protean",
    fmt: Annotated[
        str,
        typer.Option(
            "--format",
            "-f",
            help="Schema format: json (default), avro, protobuf, or all",
        ),
    ] = "json",
) -> None:
    """Generate schema files for all data-carrying domain elements."""
    if not domain and not ir:
        print("[red]Error:[/red] provide either --domain or --ir")
        raise typer.Abort()

    if domain and ir:
        print("[red]Error:[/red] --domain and --ir are mutually exclusive")
        raise typer.Abort()

    # ``SUPPORTED_FORMATS`` comes from the writer, so the CLI accepts exactly
    # the formats ``write_schemas`` supports.
    from protean.ir.generators.schema_writer import SUPPORTED_FORMATS  # noqa: PLC0415

    if fmt != _FORMAT_ALL and fmt not in SUPPORTED_FORMATS:
        allowed = ", ".join((*SUPPORTED_FORMATS, _FORMAT_ALL))
        print(
            f"[red]Error:[/red] unknown --format {fmt!r} (expected one of: {allowed})"
        )
        raise typer.Abort()

    ir_data = load_domain_ir(domain) if domain else load_ir_file(ir)

    from protean.ir.generators.schema_writer import (  # noqa: PLC0415
        write_all_schemas,
        write_ir,
        write_schemas,
    )

    if fmt == _FORMAT_ALL:
        written = write_all_schemas(ir_data, output)
    else:
        written = write_schemas(ir_data, output, fmt=fmt)
    write_ir(ir_data, output)

    print(f"[green]Wrote {len(written)} schema files to {output}/schemas/[/green]")
    for path in written:
        print(f"  {path}")


# MariaDB is accepted in ``--dialects`` and left out of this default. Its
# ``CREATE INDEX`` output matches MySQL's for the index forms the framework
# emits. Rendering both would write a second copy of each file.
_DEFAULT_INDEX_DIALECTS = "postgresql,sqlite,mssql,mysql"


def write_index_ddl(
    domain: Any,
    output_dir: str,
    dialects: list[str],
) -> list[Path]:
    """Write index DDL files for every aggregate, entity and projection with indexes.

    An element's indexes are its portable indexes and the raw indexes of its
    database model for each dialect. Writes one
    ``<table_name>.indexes.<dialect>.sql`` file per table and dialect under
    ``<output_dir>/schemas/<cluster>/``. Elements whose statements name the
    same table get one file. A dialect that renders no statement for an
    element gets no file. The function never executes the DDL.

    Returns:
        The written paths, sorted.

    Raises:
        IncorrectUsageError: When a dialect is unknown, or when the database
            of a dialect cannot create a declared index.
    """
    from protean.adapters.database.sqlalchemy import (  # noqa: PLC0415
        check_index_ddl_dialect,
    )

    # For a domain with no aggregate, entity or projection, this function never
    # calls ``render_index_ddl``. Without this check, a misspelt ``--dialects`` would
    # then report "Wrote 0 schema files".
    for dialect in dialects:
        check_index_ddl_dialect(dialect)

    output = Path(output_dir)
    written: list[Path] = []
    seen: set[tuple[str, str]] = set()

    registry = domain.registry
    # ``load_domain`` leaves no domain context active. The MySQL and SQL
    # Server index checks read ``identity_type`` from ``current_domain`` to
    # type an identifier or association column that follows the domain.
    with domain.domain_context():
        for element_type in ("AGGREGATE", "ENTITY", "PROJECTION"):
            for record in registry._elements.get(element_type, {}).values():
                written += _write_element_index_ddl(record.cls, dialects, output, seen)

    return sorted(written)


def _write_element_index_ddl(
    element_cls: Any,
    dialects: list[str],
    output: Path,
    seen: set[tuple[str, str]],
) -> list[Path]:
    """Write one index DDL file per dialect for ``element_cls`` and return the resolved paths.

    A ``(table_name, dialect)`` pair already in ``seen`` is skipped, and each
    pair that gets a file is added to it. The table name comes from the
    database model registered for the dialect, so a model's ``schema_name``
    names the table and the file. A dialect that renders no statement gets no
    file.
    """
    from protean.adapters.database.sqlalchemy import (  # noqa: PLC0415
        _database_type_for_dialect,
        _index_ddl_table_name,
        _registered_database_model,
        render_index_ddl,
    )

    cluster = short_name(_fully_qualified_name(element_cls))
    written: list[Path] = []

    for dialect in dialects:
        # Some elements, such as the outbox, are registered once per provider.
        # The copies share a table and produce identical DDL.
        model_cls = _registered_database_model(
            element_cls, _database_type_for_dialect(dialect)
        )
        table_name = _index_ddl_table_name(element_cls, model_cls)
        key = (table_name, dialect)
        if key in seen:
            continue

        statements = render_index_ddl(element_cls, dialect)
        if not statements:
            continue
        seen.add(key)

        file_dir = output / "schemas" / cluster
        file_dir.mkdir(parents=True, exist_ok=True)
        file_path = file_dir / f"{table_name}.indexes.{dialect}.sql"
        header = (
            f"-- Generated by: protean schema render --indexes\n"
            f"-- Element: {_fully_qualified_name(element_cls)}\n"
            f"-- Dialect: {dialect}\n\n"
        )
        body = "\n".join(f"{stmt};" for stmt in statements) + "\n"
        file_path.write_text(header + body, encoding="utf-8")
        written.append(file_path.resolve())

    return written


@app.command()
def render(
    domain: Annotated[
        str,
        typer.Option(
            "--domain",
            "-d",
            help="Path to the domain module (e.g. 'my_app.domain')",
        ),
    ] = "",
    indexes: Annotated[
        bool,
        typer.Option(
            "--indexes",
            help="Render index DDL to .sql files",
        ),
    ] = False,
    dialects: Annotated[
        str,
        typer.Option(
            "--dialects",
            help=f"Comma-separated dialects ({', '.join(sorted(RENDERED_INDEX_DIALECTS))})",
        ),
    ] = _DEFAULT_INDEX_DIALECTS,
    output: Annotated[
        str,
        typer.Option(
            "--output",
            "-o",
            help="Output directory (default: .protean)",
        ),
    ] = ".protean",
) -> None:
    """Render DDL files from a live domain.

    Pass --indexes, the only kind it renders, to write per-dialect CREATE
    INDEX statements to .protean/schemas/ for review or for your own
    migration tool. Protean does not execute this DDL. protean db setup
    creates the indexes on the database.
    """
    if not indexes:
        print("[red]Error:[/red] nothing to render; pass --indexes")
        raise typer.Abort()

    if not domain:
        print("[red]Error:[/red] --indexes requires --domain (live index declarations)")
        raise typer.Abort()

    from protean.adapters.database.sqlalchemy import (  # noqa: PLC0415
        check_index_ddl_dialect,
    )

    dialect_list = [d.strip() for d in dialects.split(",") if d.strip()]

    # An unknown name has no compiler. This check runs before the domain
    # loads. A typo then shows on its own, ahead of any domain-load error. No
    # file is written for a dialect that rendered nothing.
    for dialect in dialect_list:
        try:
            check_index_ddl_dialect(dialect)
        except IncorrectUsageError as exc:
            print(f"[red]Error:[/red] {exc.args[0]}")
            raise typer.Abort() from exc

    live_domain = load_domain(domain)
    try:
        written = write_index_ddl(live_domain, output, dialect_list)
    except IncorrectUsageError as exc:
        # The target database cannot create a declared index, such as a MySQL
        # key wider than InnoDB allows. The user fixes the declaration, so the
        # command reports a usage error with no traceback.
        print(f"[red]Error:[/red] {exc.args[0]}")
        raise typer.Abort() from exc

    if not written:
        print(
            "[yellow]No index declarations found on any aggregate, entity, "
            "or projection.[/yellow]"
        )
        return

    print(f"[green]Wrote {len(written)} index DDL files to {output}/schemas/[/green]")
    for path in written:
        print(f"  {path}")


@app.command()
def show(
    element: Annotated[
        str,
        typer.Argument(help="Element name or FQN to show schema for"),
    ],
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
    raw: Annotated[
        bool,
        typer.Option(
            "--raw",
            help="Output plain JSON without syntax highlighting",
        ),
    ] = False,
) -> None:
    """Show the JSON Schema of one domain element."""
    if not domain and not ir:
        print("[red]Error:[/red] provide either --domain or --ir")
        raise typer.Abort()

    if domain and ir:
        print("[red]Error:[/red] --domain and --ir are mutually exclusive")
        raise typer.Abort()

    ir_data = load_domain_ir(domain) if domain else load_ir_file(ir)

    from protean.ir.generators.schema import generate_schemas  # noqa: PLC0415

    schemas = generate_schemas(ir_data)

    schema = _resolve_element(element, schemas)

    json_str = json.dumps(schema, indent=2, sort_keys=True)
    if raw:
        typer.echo(json_str)
    else:
        syntax = Syntax(json_str, "json", theme="monokai", word_wrap=True)
        _CONSOLE.print(syntax)


def _resolve_element(name: str, schemas: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Return the schema of the element whose FQN or short name is ``name``.

    An exact FQN match takes precedence. When several elements share the short name, the
    function prints their FQNs and aborts. When none matches, it prints every
    FQN and aborts.
    """
    if name in schemas:
        return schemas[name]

    matches: list[tuple[str, dict[str, Any]]] = []
    for fqn, schema in schemas.items():
        if short_name(fqn) == name:
            matches.append((fqn, schema))

    if len(matches) == 1:
        return matches[0][1]

    if len(matches) > 1:
        print(f"[yellow]Multiple elements match '{name}':[/yellow]")
        for fqn, _ in matches:
            print(f"  {fqn}")
        print("\n[dim]Use the full FQN to disambiguate.[/dim]")
        raise typer.Abort()

    print(f"[red]Error:[/red] element '{name}' not found")
    print("\n[dim]Available elements:[/dim]")
    for fqn in sorted(schemas.keys()):
        print(f"  {fqn}")
    raise typer.Abort()
