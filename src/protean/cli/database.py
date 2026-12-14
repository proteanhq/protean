"""The ``protean db`` commands for database tables and migrations."""

import os
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer
from rich import print

from protean.adapters.database.schema_migrator import (
    _migrations_provider_name,
    migration_provider,
)
from protean.cli._helpers import handle_cli_exceptions, load_domain
from protean.cli.result import (
    EXIT_FAILURE,
    describe_exception,
    emit_usage_error,
    stdout_to_stderr,
)
from protean.exceptions import (
    ConfigurationError,
    NoDomainException,
    NotSupportedError,
)
from protean.port.event_store import EventStoreCapabilities
from protean.utils.domain_discovery import derive_domain
from protean.utils.logging import get_logger

if TYPE_CHECKING:
    from protean.domain import Domain
    from protean.port.database import SchemaMigrator

logger = get_logger(__name__)

app = typer.Typer(no_args_is_help=True)


@app.callback()
def callback() -> None:
    """Manage database tables for a Protean domain."""


@app.command()
@handle_cli_exceptions("db setup")
def setup(
    domain: Annotated[str, typer.Option(help="Domain module path")] = ".",
) -> None:
    """Create all database tables (aggregates, entities, projections, outbox).

    A SQL event store's tables are created too.
    """
    derived_domain = load_domain(domain)
    with derived_domain.domain_context():
        derived_domain.setup_database()

    print("Database tables created successfully.")


@app.command()
@handle_cli_exceptions("db drop")
def drop(
    domain: Annotated[str, typer.Option(help="Domain module path")] = ".",
    yes: Annotated[
        bool, typer.Option("--yes", "-y", help="Skip confirmation prompt")
    ] = False,
) -> None:
    """Drop all database tables.

    A SQL event store's tables are dropped too, which deletes every stored
    event, also when the store has its own database_uri.
    """
    derived_domain = load_domain(domain)
    if not yes:
        confirmed = typer.confirm(_drop_prompt(derived_domain))
        if not confirmed:
            raise typer.Abort()

    with derived_domain.domain_context():
        derived_domain.drop_database()

    print("Database tables dropped successfully.")


def _drop_prompt(domain: "Domain") -> str:
    """Return the ``db drop`` confirmation.

    The confirmation also names the stored events. It does so only when
    ``drop_database`` drops the event store's tables.
    """
    store = domain.event_store._adapter
    if (
        store is not None
        and EventStoreCapabilities.SCHEMA_MANAGEMENT in store.capabilities
    ):
        return (
            "This will drop all database tables, including the event store's, "
            "and delete every stored event. Are you sure?"
        )
    return "This will drop all database tables. Are you sure?"


@app.command()
@handle_cli_exceptions("db truncate")
def truncate(
    domain: Annotated[str, typer.Option(help="Domain module path")] = ".",
    yes: Annotated[
        bool, typer.Option("--yes", "-y", help="Skip confirmation prompt")
    ] = False,
) -> None:
    """Delete all rows from every table, preserving the schema."""
    if not yes:
        confirmed = typer.confirm(
            "This will delete all data from every table. Are you sure?"
        )
        if not confirmed:
            raise typer.Abort()

    derived_domain = load_domain(domain)
    with derived_domain.domain_context():
        derived_domain.truncate_database()

    print("All table data deleted successfully.")


@app.command(name="setup-outbox")
@handle_cli_exceptions("db setup-outbox")
def setup_outbox(
    domain: Annotated[str, typer.Option(help="Domain module path")] = ".",
) -> None:
    """Create only outbox tables (for stream subscription migration)."""
    derived_domain = load_domain(domain)
    try:
        with derived_domain.domain_context():
            derived_domain.setup_outbox()
    except ConfigurationError as exc:
        print(f"Error: {exc.args[0]}")
        raise typer.Abort() from exc

    print("Outbox tables created successfully.")


def _with_migrator[T](
    derived_domain: "Domain",
    directory: Path,
    provider: str | None,
    action: "Callable[[SchemaMigrator], T]",
) -> T:
    """Run ``action`` on the schema migrator of a checked provider.

    When ``provider`` is None, the name comes from the ``alembic.ini`` in
    ``directory``. A ``ConfigurationError`` or ``NotSupportedError`` is
    printed and aborts the command.
    """
    try:
        with derived_domain.domain_context():
            name = (
                provider
                if provider is not None
                else _migrations_provider_name(directory)
            )
            checked = migration_provider(derived_domain, name)
            return action(checked.schema_migrator(directory))
    except (ConfigurationError, NotSupportedError) as exc:
        # Rich's print would read "[sqlite]" in an install hint such as
        # "protean[sqlite]" as markup and drop it.
        typer.echo(f"Error: {exc.args[0]}")
        raise typer.Abort() from exc


def _load_migrations_domain(domain: str, *, connect: bool = True) -> "Domain":
    """Load and initialize the domain at ``domain``, or print a ``ConfigurationError`` and abort.

    Any ``ConfigurationError`` from loading or initializing the domain is
    printed as ``Error: <message>`` with no traceback. Examples are a provider
    that declares ``SCHEMA_MIGRATIONS`` without ``SchemaMigrationDatabasePort``,
    an unknown provider type and a missing ``default`` database.
    """
    try:
        return load_domain(domain, connect=connect)
    except ConfigurationError as exc:
        # The domain refuses a provider that declares SCHEMA_MIGRATIONS without
        # the port at init, before ``_with_migrator`` can report it. The other
        # configuration mistakes get the same message without a traceback.
        msg = f"Error: {exc}"
        logger.error(msg)
        typer.echo(msg)
        raise typer.Abort() from exc


DomainOption = Annotated[str, typer.Option(help="Domain module path")]
DirectoryOption = Annotated[
    str, typer.Option(help="Folder that holds the provider's migrations")
]
SqlOption = Annotated[
    bool,
    typer.Option("--sql", help="Print the SQL instead of running it, offline"),
]


@app.command(name="init")
@handle_cli_exceptions("db init")
def init(
    domain: DomainOption = ".",
    provider: Annotated[
        str, typer.Option(help="Name of the provider the migrations belong to")
    ] = "default",
    directory: Annotated[
        str, typer.Option(help="Folder to create the migrations in")
    ] = "migrations",
) -> None:
    """Create a migrations folder for one database provider."""
    derived_domain = _load_migrations_domain(domain)
    # Record the path the domain was loaded from, which is PROTEAN_DOMAIN when
    # it is set, so a plain ``alembic`` run loads the same domain.
    domain_path = os.environ.get("PROTEAN_DOMAIN") or domain
    _with_migrator(
        derived_domain,
        Path(directory),
        provider,
        lambda migrator: migrator.init(domain_path),
    )

    typer.echo(f"Created migrations for provider '{provider}' in {directory}.")


def _require_message(value: str | None) -> str:
    # A blank message would name the migration file by its hash alone. Older
    # Typer releases do not stop on a missing required option: they pass
    # ``None`` to this callback and then run the command with it.
    if value is None or not value.strip():
        raise typer.BadParameter("describe what the migration changes")
    return value


@app.command(name="migrate")
@handle_cli_exceptions("db migrate")
def migrate(
    message: Annotated[
        str,
        typer.Option(
            "--message",
            "-m",
            help="What the migration changes",
            callback=_require_message,
        ),
    ],
    domain: DomainOption = ".",
    directory: DirectoryOption = "migrations",
) -> None:
    """Write a migration for the changes between the model and the database."""
    derived_domain = _load_migrations_domain(domain)
    path = _with_migrator(
        derived_domain,
        Path(directory),
        None,
        lambda migrator: migrator.migrate(message),
    )

    if path is None:
        typer.echo("No changes detected; no migration written.")
    else:
        typer.echo(f"Wrote migration {path}.")


@app.command(name="upgrade")
@handle_cli_exceptions("db upgrade")
def upgrade(
    revision: Annotated[
        str, typer.Argument(help="Revision to upgrade to, such as head or +1")
    ] = "head",
    domain: DomainOption = ".",
    directory: DirectoryOption = "migrations",
    sql: SqlOption = False,
) -> None:
    """Apply migrations to the database, up to the latest by default."""
    derived_domain = _load_migrations_domain(domain, connect=not sql)
    _with_migrator(
        derived_domain,
        Path(directory),
        None,
        lambda migrator: migrator.upgrade(revision, sql=sql),
    )

    # With --sql, the output is the SQL script, and a message would break it.
    if not sql:
        typer.echo(f"Upgraded the database to {revision}.")


# ``ignore_unknown_options`` lets ``-1`` through as the revision, where Click
# would reject it as an unknown option.
@app.command(name="downgrade", context_settings={"ignore_unknown_options": True})
@handle_cli_exceptions("db downgrade")
def downgrade(
    revision: Annotated[
        str,
        typer.Argument(
            help="Revision to downgrade to, such as -1, a revision id or base. "
            "With --sql, a range such as head:base."
        ),
    ],
    domain: DomainOption = ".",
    directory: DirectoryOption = "migrations",
    sql: SqlOption = False,
) -> None:
    """Revert migrations in the database, down to the revision given."""
    derived_domain = _load_migrations_domain(domain, connect=not sql)
    _with_migrator(
        derived_domain,
        Path(directory),
        None,
        lambda migrator: migrator.downgrade(revision, sql=sql),
    )

    if not sql:
        typer.echo(f"Downgraded the database to {revision}.")


@app.command(name="check")
@handle_cli_exceptions("db check")
def check(
    domain: DomainOption = ".",
    directory: DirectoryOption = "migrations",
) -> None:
    """Report the differences between the database and the table definitions.

    Exits 0 when they agree, 1 when they differ, and 2 on a usage or
    environment error, with the message on stderr.
    """
    found = _differences(domain, Path(directory))
    if not found:
        typer.echo("The database matches the table definitions.")
        return
    for line in found:
        typer.echo(line)
    raise typer.Exit(code=EXIT_FAILURE)


def _differences(domain_path: str, directory: Path) -> list[str]:
    """Return the differences ``check`` reports.

    The command exits 2 and writes the message to stderr when it cannot load
    the domain, reach the database, or read or check the migrations.
    """
    # ``load_domain`` and ``_with_migrator`` abort, which exits 1, the code
    # for a difference, so this loads the domain and the migrator itself.
    try:
        with stdout_to_stderr():
            derived_domain = derive_domain(domain_path)
    except NoDomainException as exc:
        emit_usage_error(
            as_json=False, message=f"Error loading Protean domain: {exc.args[0]}"
        )
    except Exception as exc:  # noqa: BLE001 - importing the domain runs user code
        emit_usage_error(
            as_json=False,
            message=f"Error loading Protean domain: {describe_exception(exc)}",
        )
    assert derived_domain is not None

    try:
        with stdout_to_stderr():
            derived_domain.init()
    except Exception as exc:  # noqa: BLE001 - an environment error, such as an unreachable database
        emit_usage_error(
            as_json=False, message=f"Error initialising Protean domain: {exc}"
        )

    try:
        with derived_domain.domain_context():
            provider = migration_provider(
                derived_domain, _migrations_provider_name(directory)
            )
            return provider.schema_migrator(directory).check()
    except (ConfigurationError, NotSupportedError) as exc:
        emit_usage_error(as_json=False, message=f"Error: {exc.args[0]}")
