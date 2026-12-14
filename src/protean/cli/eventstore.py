"""CLI commands that check the event store, print its DDL, prune its events and manage its dead-letter queue."""

from __future__ import annotations

import asyncio
import functools
import json
from collections.abc import Iterator
from contextlib import contextmanager
from enum import StrEnum
from typing import TYPE_CHECKING, Annotated, Any, NoReturn, cast

import typer
from rich import print
from rich.table import Table

from protean.cli._helpers import CTX_LOG_CONFIGURED, handle_cli_exceptions, load_domain
from protean.cli.result import (
    EXIT_FAILURE,
    build_envelope,
    emit_usage_error,
    route_logs_to_stderr,
)
from protean.exceptions import ConfigurationError
from protean.utils.dlq import collect_failed_streams, exhausted_records

if TYPE_CHECKING:
    from protean.adapters.event_store.sql.store import SqlEventStore
    from protean.domain import Domain
    from protean.infra.event_store import EventStore
    from protean.server.engine import Engine
    from protean.server.subscription.event_store_subscription import (
        EventStoreSubscription,
    )
    from protean.server.subscription_status import SubscriptionStatus
    from protean.utils.dlq import SubscriptionInfo
    from protean.utils.eventing import Message

app = typer.Typer(no_args_is_help=True)
dlq_app = typer.Typer(no_args_is_help=True)
app.add_typer(dlq_app, name="dlq")


@app.callback()
def callback() -> None:
    """Inspect and maintain the event store."""


class DdlDialect(StrEnum):
    """A database ``protean eventstore ddl`` compiles for."""

    SQLITE = "sqlite"
    POSTGRESQL = "postgresql"


def _require_sql_store(domain: Domain, command: str) -> SqlEventStore:
    """Return the domain's SQL event store, or exit ``EXIT_USAGE``.

    Call it inside the domain's context.
    """
    provider = domain.config["event_store"]["provider"]
    if provider != "sql":
        emit_usage_error(
            as_json=False,
            message=(
                f"`protean eventstore {command}` applies to the 'sql' event store "
                f"provider only. This domain's event store uses provider "
                f"'{provider}'."
            ),
        )
    return cast("SqlEventStore", domain.event_store._require_adapter())


def _check_schema_option(dialect_name: str, schema: str | None) -> None:
    """Exit ``EXIT_USAGE`` when ``--schema`` is blank or given for SQLite."""
    if schema is None:
        return
    if dialect_name == DdlDialect.SQLITE:
        emit_usage_error(
            as_json=False,
            message="SQLite has no schemas. Remove --schema, or pass "
            "--dialect postgresql.",
        )
    if not schema.strip():
        emit_usage_error(
            as_json=False,
            message="--schema needs a schema name. Remove it to use the store's.",
        )


@app.command()
@handle_cli_exceptions("eventstore ddl")
def ddl(
    domain: Annotated[str, typer.Option(help="Domain module path")] = ".",
    dialect: Annotated[
        DdlDialect | None,
        typer.Option(help="Database to compile for. Defaults to the store's."),
    ] = None,
    schema: Annotated[
        str | None,
        typer.Option(help="PostgreSQL schema of the tables. Defaults to the store's."),
    ] = None,
) -> None:
    """Print the SQL statements that create the SQL event store's tables.

    Prints CREATE TABLE for messages and snapshots and CREATE INDEX for their
    indexes, and runs none of them. The statements target the store's database
    and schema. --dialect sets another database and --schema another
    PostgreSQL schema. Exits 2 when the event store is not the sql provider,
    when --schema is given for SQLite, or when --schema is blank.
    """
    derived_domain = load_domain(domain)
    with derived_domain.domain_context():
        store = _require_sql_store(derived_domain, "ddl")
        dialect_name = dialect.value if dialect is not None else store._backend
        _check_schema_option(dialect_name, schema)
        if dialect_name == DdlDialect.POSTGRESQL and schema is None:
            schema = store._schema

    # The renderer imports SQLAlchemy, which the memory event store does not need.
    from protean.adapters.event_store.sql.schema import render_ddl  # noqa: PLC0415

    # ``typer.echo`` leaves long lines whole, so the output stays valid SQL.
    typer.echo("\n\n".join(render_ddl(dialect_name, schema)))


def _stored_position(status: SubscriptionStatus) -> int:
    """Return the global position ``status``'s subscription stored, or -1.

    -1 stands for no stored position, an unknown status or an unreadable
    position. Each of them blocks the subscription's category.
    """
    if status.status == "unknown" or status.current_position is None:
        return -1
    try:
        return int(status.current_position)
    except ValueError:
        return -1


def _read_positions(statuses: list[SubscriptionStatus]) -> dict[str, int]:
    """Map each category, and ``$all``, to the lowest position its subscriptions stored.

    A subscription on one stream counts for the stream's category.
    """
    positions: dict[str, int] = {}
    for status in statuses:
        key = status.stream_category.partition("-")[0]
        position = _stored_position(status)
        positions[key] = min(position, positions.get(key, position))
    return positions


def _failed_positions(
    event_store: EventStore, statuses: list[SubscriptionStatus]
) -> frozenset[int]:
    """Return the global positions the subscriptions recorded as Failed or Exhausted.

    A read error propagates, so prune deletes nothing when a set is incomplete.
    """
    from protean.server.subscription.event_store_subscription import (  # noqa: PLC0415
        reconstruct_unresolved,
    )

    positions: set[int] = set()
    for status in statuses:
        # An event-store status always names both streams.
        recovery_stream = cast("str", status.recovery_checkpoint_stream)
        failed_stream = cast("str", status.failed_positions_stream)
        # The Exhausted set is read before and after the unresolved set. A
        # position that moves between Failed and Exhausted once during the
        # reads, as a retry that exhausts it or a ``dlq replay`` that reopens
        # it, is then in one of the three reads.
        positions.update(exhausted_records(event_store, failed_stream))
        unresolved, _, _ = reconstruct_unresolved(
            event_store, recovery_stream, failed_stream
        )
        positions.update(unresolved)
        positions.update(exhausted_records(event_store, failed_stream))
    return frozenset(positions)


# The categories of the streams that record a subscription's progress. Rule 1
# would cover every record of one named with ``--stream``, and the dead-letter
# queue reads the whole of a ``failed-*`` stream.
_SUBSCRIPTION_CATEGORIES = frozenset({"position", "recovery", "failed"})


def _check_scope_options(category: str | None, stream: str | None) -> None:
    """Exit ``EXIT_USAGE`` when ``--category`` or ``--stream`` cannot match a stream.

    Also exits when ``--stream`` names a subscription's own stream.
    """
    if category is not None and "-" in category:
        emit_usage_error(
            as_json=False,
            message=f"--category {category!r} holds a '-', which no category name holds.",
        )
    if stream is None:
        return
    stream_category = stream.partition("-")[0]
    if stream_category in _SUBSCRIPTION_CATEGORIES:
        emit_usage_error(
            as_json=False,
            message=(
                f"--stream {stream!r} names a subscription's position, recovery "
                "or failed-positions stream, which prune keeps whole."
            ),
        )
    if category is not None and stream_category != category:
        emit_usage_error(
            as_json=False,
            message=f"--stream {stream!r} is not in --category {category!r}.",
        )


def _check_not_process_manager(domain: Domain, stream: str | None) -> None:
    """Exit ``EXIT_USAGE`` when ``--stream`` names a process manager's stream.

    A process manager counts the transitions it reads to find the expected
    version of its next write, so a pruned stream fails every later write.
    """
    if stream is None:
        return
    categories = {
        record.cls.meta_.stream_category
        for record in domain.registry.process_managers.values()
    }
    if stream.partition("-")[0] in categories:
        emit_usage_error(
            as_json=False,
            message=(
                f"--stream {stream!r} names a process manager's stream, which "
                "prune keeps whole."
            ),
        )


def _subscription_streams(statuses: list[SubscriptionStatus]) -> list[str]:
    """Return the position and recovery-checkpoint streams ``statuses`` name."""
    streams = {
        stream
        for status in statuses
        for stream in (status.position_stream, status.recovery_checkpoint_stream)
        if stream is not None
    }
    return sorted(streams)


def _print_counts(title: str, counts: dict[str, int]) -> None:
    """Print the events per category under ``title``, and their total."""
    typer.echo(f"{title}:")
    for category in sorted(counts):
        typer.echo(f"  {category}: {counts[category]}")
    typer.echo(f"Total: {sum(counts.values())}")


@app.command()
@handle_cli_exceptions("eventstore prune")
def prune(
    domain: Annotated[str, typer.Option(help="Domain module path")] = ".",
    category: Annotated[
        str | None, typer.Option(help="Prune only the streams of this category")
    ] = None,
    stream: Annotated[
        str | None,
        typer.Option(help="Prune only this stream, whether or not it has a snapshot"),
    ] = None,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Print the counts and delete nothing")
    ] = False,
    yes: Annotated[
        bool, typer.Option("--yes", "-y", help="Skip the confirmation prompt")
    ] = False,
) -> None:
    """Delete the SQL event store's events that snapshots cover and every subscription read.

    An event is deleted when its stream's latest snapshot covers it, every
    event-store subscription on its category and on $all has read it, no
    subscription recorded it as Failed or Exhausted, and it is not its
    stream's newest event. --stream prunes one stream, with or without a
    snapshot. A run without --category or --stream also deletes the older
    subscription records: every message of the position and recovery-checkpoint
    stream of each registered event-store subscription, except the newest
    message and the messages a $all subscription has not read. The command
    prints the events it would delete per category and the subscription records
    as a separate count, and asks for confirmation. Exits 2 when the event store
    is not the sql provider, when --stream names a subscription's position, recovery or
    failed-positions stream or a process manager's stream, and when
    --category and --stream cannot match a stream.
    """
    from protean.server.subscription_status import (  # noqa: PLC0415
        collect_subscription_statuses,
    )

    _check_scope_options(category, stream)
    derived_domain = load_domain(domain)
    with derived_domain.domain_context():
        store = _require_sql_store(derived_domain, "prune")
        _check_not_process_manager(derived_domain, stream)
        # Positions are read before the failed records. A subscription records
        # a failure before it stores a position past it, so every failure
        # below a stored position is in the failed reads.
        statuses = [
            status
            for status in collect_subscription_statuses(derived_domain)
            if status.subscription_type == "event_store"
        ]
        read_positions = _read_positions(statuses)
        failed_positions = _failed_positions(derived_domain.event_store, statuses)
    # A scoped run deletes events only.
    trimmed = (
        _subscription_streams(statuses) if category is None and stream is None else []
    )

    # The prune module imports SQLAlchemy, which the memory event store does
    # not need.
    from protean.adapters.event_store.sql.prune import (  # noqa: PLC0415
        ALL_CATEGORIES,
        prune_events,
    )

    run = functools.partial(
        prune_events,
        store,
        read_positions=read_positions,
        failed_positions=failed_positions,
        category=category,
        stream=stream,
    )
    counts = run(dry_run=True)
    _print_counts("Events to delete", counts)
    trim = functools.partial(
        _trim, store, trimmed, read_limit=read_positions.get(ALL_CATEGORIES)
    )
    records = trim("Subscription records to delete", dry_run=True)
    if dry_run or not (counts or records):
        return

    if counts:
        _print_event_warnings(stream)
    typer.echo(
        "A $all subscription that reads from before the deleted messages waits "
        "gap_timeout_seconds at each deleted position."
    )
    if not yes:
        typer.confirm("Delete these events and records?", abort=True)
    _print_counts("Deleted events", run(dry_run=False))
    trim("Deleted subscription records", dry_run=False)


def _trim(
    store: SqlEventStore,
    streams: list[str],
    title: str,
    *,
    read_limit: int | None,
    dry_run: bool,
) -> int:
    """Delete the subscription records ``trim_streams`` allows, and print the count.

    With ``dry_run`` deletes nothing. Prints nothing and returns 0 when
    ``streams`` is empty.
    """
    if not streams:
        return 0
    from protean.adapters.event_store.sql.prune import trim_streams  # noqa: PLC0415

    count = trim_streams(store, streams=streams, read_limit=read_limit, dry_run=dry_run)
    typer.echo(f"{title}: {count}")
    return count


def _print_event_warnings(stream: str | None) -> None:
    """Print what a deleted event breaks."""
    typer.echo(
        "Once these events are deleted, a load that needs one of them raises "
        "ObjectNotFoundError, such as an at_version or as_of before the "
        "stream's snapshot."
    )
    if stream is not None:
        typer.echo(
            "A load of the stream's current state also raises when it would "
            "replay a deleted event."
        )


@app.command()
@handle_cli_exceptions("eventstore verify")
def verify(
    ctx: typer.Context,
    domain: Annotated[str, typer.Option(help="Domain module path")] = ".",
    as_json: Annotated[
        bool, typer.Option("--json", help="Emit the report as the shared CLI envelope")
    ] = False,
) -> None:
    """Check the event store's internal consistency (read-only).

    The check covers four rules. Each stream's positions have no gaps. The
    store-wide ``global_position`` only rises. Each message id is unique. No
    snapshot holds a version above the last position of its aggregate stream.

    The command exits 0 when every rule holds. It exits 1 when the check finds
    a violation. It exits 2 when it cannot connect to the event store. Under
    ``--json`` it also exits 2 when the domain cannot be loaded.

    The check covers internal consistency only. The database's own tools run
    physical backup and restore.
    """
    if as_json:
        # Route logs to stderr before the domain import so a stray import-time
        # log cannot corrupt the machine payload on stdout.
        route_logs_to_stderr(
            log_already_configured=bool((ctx.obj or {}).get(CTX_LOG_CONFIGURED))
        )

    derived_domain = load_domain(domain, as_json=as_json)
    with derived_domain.domain_context():
        try:
            report = derived_domain.event_store.verify()
        except ConfigurationError as exc:
            # The Message DB adapter opens its first connection inside
            # ``verify()``. A connection error is raised from that call. The
            # driver's message spans several lines. The join puts it on one
            # stderr line.
            emit_usage_error(as_json=as_json, message=" ".join(str(exc).split()))

    if as_json:
        envelope = build_envelope(
            status="pass" if report.ok else "fail",
            data=report.as_dict(),
            diagnostics=[],
        )
        typer.echo(json.dumps(envelope, indent=2, sort_keys=True, default=str))
        if not report.ok:
            raise typer.Exit(code=EXIT_FAILURE)
        return

    if report.ok:
        print(
            f"Event store is consistent: {report.message_count} message(s) across "
            f"{report.stream_count} stream(s), 0 violations."
        )
        return

    table = Table(title="Event store integrity violations")
    table.add_column("Kind", style="red")
    table.add_column("Stream")
    table.add_column("Position", justify="right")
    table.add_column("Detail")
    for violation in report.violations:
        table.add_row(
            violation.kind,
            violation.stream or "-",
            "-" if violation.position is None else str(violation.position),
            violation.detail,
        )
    print(table)
    print(
        f"\n{len(report.violations)} violation(s) across {report.message_count} "
        f"message(s) and {report.stream_count} stream(s)."
    )
    raise typer.Exit(code=EXIT_FAILURE)


@dlq_app.callback()
def dlq_callback() -> None:
    """Manage event-store dead-letter (exhausted) positions."""


def _select_failed_streams(
    domain: Domain, subscription: str | None
) -> list[tuple[SubscriptionInfo, str]]:
    """Return the (subscription, failed stream) pairs, filtered by stream category.

    ``subscription`` is a stream category. The broker ``dlq`` commands accept
    the same value. When it is ``None``, every pair is returned. The caller
    reports an unknown category as a usage error.
    """
    pairs = collect_failed_streams(domain)
    if subscription:
        pairs = [p for p in pairs if p[0].stream_category == subscription]
    return pairs


def _read_failing_event(
    event_store: EventStore, record: Message, position: int
) -> Message | None:
    """Return the event that ``record`` failed on, or ``None``.

    The read uses the ``stream_name`` and ``stream_position`` stored on the
    record. A record written before those fields existed has neither. The read then
    uses the origin category stream in the record's ``domain.origin_stream``, at
    the global ``position``.

    The event read must carry the record's global ``position``, which names one
    message across the store. A match on the per-stream position would accept a
    different message in two cases. Store reads are inclusive (``>= position``).
    When the requested message is gone, the read returns the next one. After a
    restore drops the end of a stream, a later append can reuse a dropped
    position. On a mismatch the function returns ``None``. Without the
    check, ``inspect`` would print an unrelated event. ``replay`` would dispatch
    that event and mark the requested position resolved.
    """
    stream_name = record.data.get("stream_name")
    stream_position = record.data.get("stream_position")

    if stream_name and stream_position is not None:
        # A specific stream is read by its own per-stream position.
        messages = event_store.read(stream_name, position=stream_position, limit=1)
    else:
        domain_meta = record.metadata.domain if record.metadata else None
        origin_stream = domain_meta.origin_stream if domain_meta else None
        if not origin_stream:
            return None
        # A category read spans streams, so it is keyed by global position.
        messages = event_store.read(origin_stream, position=position, limit=1)

    if not messages:
        return None
    es_meta = messages[0].metadata.event_store if messages[0].metadata else None
    if es_meta is None:
        return None
    return messages[0] if es_meta.global_position == position else None


def _exhausted_owners(
    event_store: EventStore,
    pairs: list[tuple[SubscriptionInfo, str]],
    position: int,
) -> list[tuple[SubscriptionInfo, str, Message]]:
    """Return the owners whose latest status for ``position`` is Exhausted.

    Each owner is a (subscription, failed stream, record) tuple. Handlers on the
    same stream process the same events, so one global position can be exhausted
    in more than one subscription's failed stream. ``replay`` and ``purge`` act
    on one handler's copy. The caller uses the list to detect the ambiguity.

    ``exhausted_records`` keeps only the last status of each position, so a
    position already resolved or purged is left out. Acting on it again would
    re-run a handler or re-mark a position the operator already cleared.
    """
    owners: list[tuple[SubscriptionInfo, str, Message]] = []
    for info, failed_stream in pairs:
        record = exhausted_records(event_store, failed_stream).get(position)
        if record is not None:
            owners.append((info, failed_stream, record))
    return owners


def _resolve_exhausted_owner(
    event_store: EventStore,
    domain: Domain,
    subscription: str | None,
    handler: str | None,
    position: int,
) -> tuple[SubscriptionInfo, str, Message]:
    """Return the one owner of the exhausted ``position``, or abort.

    ``subscription`` filters by stream category. ``handler`` filters by the
    handler identity that ``list`` prints: its ``subscription_fqn`` or its class
    name. The function aborts with a usage error in these cases:

    - ``subscription`` names no event-store subscription.
    - ``handler`` names no event-store subscription.
    - No subscription lists the position as exhausted.
    - More than one subscription lists it after both filters. Two handlers on
      one stream share a category, so only ``handler`` tells them apart.
    """
    pairs = _select_failed_streams(domain, subscription)
    if subscription and not pairs:
        emit_usage_error(
            as_json=False,
            message=f"No event-store subscription found for stream category '{subscription}'.",
        )
    if handler:
        pairs = [
            p for p in pairs if handler in (p[0].subscription_fqn, p[0].handler_name)
        ]
        if not pairs:
            emit_usage_error(
                as_json=False,
                message=f"No event-store subscription found for handler '{handler}'.",
            )

    owners = _exhausted_owners(event_store, pairs, position)
    if not owners:
        emit_usage_error(
            as_json=False, message=f"No exhausted position {position} found."
        )
    if len(owners) > 1:
        handlers = ", ".join(sorted(o[0].subscription_fqn for o in owners))
        emit_usage_error(
            as_json=False,
            message=(
                f"Position {position} is exhausted in multiple subscriptions "
                f"({handlers}). Pass --handler to choose one."
            ),
        )
    return owners[0]


def _still_exhausted_or_abort(
    event_store: EventStore, failed_stream: str, position: int
) -> None:
    """Abort unless the latest status of ``position`` in ``failed_stream`` is Exhausted.

    ``replay`` and ``purge`` resolve the owner before they prompt. The operator
    can wait at the prompt for a while. In that time another operator's
    replay or purge can clear the same position. Both commands call this check
    right before they act. The check and the action are still two separate steps
    on an append-only stream, so another operator can still act between them. A
    full guard needs a conditional append, which the failed streams do not have.
    """
    if position not in exhausted_records(event_store, failed_stream):
        emit_usage_error(
            as_json=False,
            message=(
                f"Position {position} is no longer exhausted: another replay or "
                f"purge cleared it while this command was waiting. Nothing was done."
            ),
        )


def _expired_command_abort(position: int) -> NoReturn:
    """Abort ``replay`` for a command whose deadline has passed."""
    emit_usage_error(
        as_json=False,
        message=(
            f"Position {position} targets a command whose deadline has "
            f"passed; the engine would skip its handler. Purge it instead."
        ),
    )


def _unexpired_or_abort(event: Message, position: int) -> None:
    """Abort when ``event`` is a command whose deadline has passed.

    The engine skips an expired command. Its handler never runs, but
    ``handle_message`` reports the message handled, so a replay would write a
    ``Resolved`` record with nothing run. ``replay_exhausted`` refuses an expired
    command itself and returns ``ReplayOutcome.EXPIRED``. ``replay`` then aborts
    with the same usage error this check raises.

    ``replay`` calls this check twice. The first call comes before the
    confirmation prompt, so the operator learns early. The second comes right
    before the dispatch. The engine checks the deadline again after
    ``replay_exhausted`` does. The deadline can pass between those two checks.
    The engine then skips the handler. Replay still writes a ``Resolved``
    record. A fix needs the
    engine to report a skipped dispatch apart from a successful one. Events
    carry no deadline, so an event always passes.
    """
    headers = event.metadata.headers if event.metadata else None
    if headers and headers.is_expired():
        _expired_command_abort(position)


@contextmanager
def _redrive_engine(domain: Domain) -> Iterator[Engine]:
    """Yield an engine for ``replay`` and close its event loop on exit.

    ``replay`` dispatches through the engine's wired subscriptions: a
    ``CommandDispatcher`` for a command stream, the handler class otherwise.
    ``Engine()`` opens its own event loop. ``asyncio.run`` never uses that loop.
    Without the close, the in-process CLI test runner would leak a loop on each
    call. ``Engine.__init__`` closes its own loop when the construction fails.
    """
    from protean.server import Engine  # noqa: PLC0415

    engine = Engine(domain, test_mode=True)
    try:
        yield engine
    finally:
        engine.loop.close()


def _owner_subscription(
    engine: Engine, failed_stream: str
) -> EventStoreSubscription | None:
    """Return the event-store subscription that writes ``failed_stream``, or ``None``.

    The match uses the failed-positions stream name. The subscription and
    ``collect_failed_streams`` derive that name the same way. A command stream
    therefore resolves to its ``CommandDispatcher`` subscription.
    """
    from protean.server.subscription.event_store_subscription import (  # noqa: PLC0415
        EventStoreSubscription,
    )

    for sub in engine.subscriptions.values():
        if (
            isinstance(sub, EventStoreSubscription)
            and sub.failed_positions_stream == failed_stream
        ):
            return sub
    return None


def _routable_or_abort(
    owner_sub: EventStoreSubscription, event: Message, position: int
) -> None:
    """Abort unless ``owner_sub`` can route ``event`` to a handler.

    A ``CommandDispatcher`` serves a command stream and looks the handler up by
    command type. When the lookup finds nothing, the dispatcher only logs, and
    the engine still reports the message handled. A replay would then write a
    ``Resolved`` record with no handler run. The lookup fails in two cases. The
    command's handler is gone or has a new name, and another handler keeps the
    category's dispatcher. The stored message no longer deserializes. An event
    handler, a projector and a process manager route to themselves, so they
    pass without a lookup.
    """
    from protean.server.engine import CommandDispatcher  # noqa: PLC0415

    handler = owner_sub.handler
    if not isinstance(handler, CommandDispatcher):
        return
    if handler.resolve_handler(event) is None:
        emit_usage_error(
            as_json=False,
            message=(
                f"The command dispatcher has no handler for the message at "
                f"position {position}. Replay would report the position resolved "
                f"without running anything. Restore the handler or purge the "
                f"position."
            ),
        )


@dlq_app.command(name="list")
@handle_cli_exceptions("eventstore dlq list")
def list_dlq(
    ctx: typer.Context,
    domain: Annotated[str, typer.Option(help="Domain module path")] = ".",
    subscription: Annotated[
        str | None,
        typer.Option(help="Filter by stream category (e.g. 'shop::order')"),
    ] = None,
    output_json: Annotated[
        bool,
        typer.Option("--json", help="Output raw JSON instead of a table"),
    ] = False,
) -> None:
    """List exhausted positions, grouped by subscription.

    Under ``--json`` the output is the shared CLI result envelope.
    ``data.subscriptions`` holds one entry per subscription, with ``handler``,
    ``stream_category`` and the ``exhausted`` positions.
    """
    if output_json:
        # Route logs to stderr before the domain import so a stray import-time
        # log cannot corrupt the machine payload on stdout.
        route_logs_to_stderr(
            log_already_configured=bool((ctx.obj or {}).get(CTX_LOG_CONFIGURED))
        )

    derived_domain = load_domain(domain, as_json=output_json)

    with derived_domain.domain_context():
        event_store = derived_domain.event_store

        pairs = _select_failed_streams(derived_domain, subscription)
        if subscription and not pairs:
            emit_usage_error(
                as_json=output_json,
                message=f"No event-store subscription found for stream category '{subscription}'.",
            )

        subscriptions: list[dict[str, Any]] = []
        for info, failed_stream in pairs:
            exhausted = sorted(exhausted_records(event_store, failed_stream))
            if not exhausted:
                continue
            subscriptions.append(
                {
                    "handler": info.subscription_fqn,
                    "stream_category": info.stream_category,
                    "exhausted": exhausted,
                }
            )

    if output_json:
        envelope = build_envelope(
            status="pass",
            data={"subscriptions": subscriptions},
            diagnostics=[],
        )
        typer.echo(json.dumps(envelope, indent=2, sort_keys=True, default=str))
        return

    if not subscriptions:
        print("No exhausted positions.")
        return

    table = Table(title=f"Exhausted positions: {derived_domain.name}")
    table.add_column("Handler", style="bold")
    table.add_column("Stream Category")
    table.add_column("Exhausted Positions", style="red")

    total = 0
    for sub in subscriptions:
        positions = sub["exhausted"]
        total += len(positions)
        table.add_row(
            sub["handler"],
            sub["stream_category"],
            ", ".join(str(p) for p in positions),
        )

    print(table)
    print(
        f"\n{total} exhausted position(s) across {len(subscriptions)} subscription(s)."
    )


@dlq_app.command()
@handle_cli_exceptions("eventstore dlq inspect")
def inspect(
    ctx: typer.Context,
    position: Annotated[int, typer.Argument(help="Exhausted global position")],
    domain: Annotated[str, typer.Option(help="Domain module path")] = ".",
    subscription: Annotated[
        str | None,
        typer.Option(help="Stream category to search in"),
    ] = None,
    output_json: Annotated[
        bool,
        typer.Option("--json", help="Output raw JSON instead of a table"),
    ] = False,
) -> None:
    """Re-read the failing event behind an exhausted position.

    Under ``--json`` the output is the shared CLI result envelope, with
    ``position``, ``type``, ``global_position`` and ``data`` under ``data``.
    """
    if output_json:
        route_logs_to_stderr(
            log_already_configured=bool((ctx.obj or {}).get(CTX_LOG_CONFIGURED))
        )

    derived_domain = load_domain(domain, as_json=output_json)

    with derived_domain.domain_context():
        event_store = derived_domain.event_store

        pairs = _select_failed_streams(derived_domain, subscription)
        if subscription and not pairs:
            emit_usage_error(
                as_json=output_json,
                message=f"No event-store subscription found for stream category '{subscription}'.",
            )

        # Every owner's record names the same global position, so the first
        # one re-reads the same event.
        owners = _exhausted_owners(event_store, pairs, position)
        if not owners:
            emit_usage_error(
                as_json=output_json,
                message=f"No exhausted position {position} found.",
            )
        record = owners[0][2]

        event = _read_failing_event(event_store, record, position)
        if event is None:
            emit_usage_error(
                as_json=output_json,
                message=f"Could not re-read the event for exhausted position {position}.",
            )

        headers = event.metadata.headers if event.metadata else None
        event_type = (headers.type if headers else None) or "unknown"
        es_meta = event.metadata.event_store if event.metadata else None
        global_position = es_meta.global_position if es_meta else None
        event_data = event.data

    if output_json:
        envelope = build_envelope(
            status="pass",
            data={
                "position": position,
                "type": event_type,
                "global_position": global_position,
                "data": event_data,
            },
            diagnostics=[],
        )
        typer.echo(json.dumps(envelope, indent=2, sort_keys=True, default=str))
        return

    print(f"[bold]Position:[/bold]         {position}")
    print(f"[bold]Type:[/bold]             {event_type}")
    print(f"[bold]Global Position:[/bold]  {global_position}")
    print("\n[bold]Data:[/bold]")
    print(json.dumps(event_data, indent=2, default=str))


def _double_apply_line(info: SubscriptionInfo, event: Message, position: int) -> str:
    """Return the replay side-effect warning for the confirmation prompt.

    Every replay re-runs the handler and can apply its side effects again.
    Replay dispatches outside the subscription's normal flow and never reads the
    idempotency store. An exhausted command also has no recorded success for
    deduplication. An idempotency key is the operator's only means to make a
    command re-run idempotent.
    """
    headers = event.metadata.headers if event.metadata else None
    idempotency_key = headers.idempotency_key if headers else None
    if info.is_command_handler and idempotency_key:
        return (
            f"Position {position} targets a command with an idempotency key. Replay "
            f"dispatches out-of-band without the idempotency store, so it re-runs "
            f"the handler; its side effects apply again unless the handler itself "
            f"honours the key."
        )
    if info.is_command_handler:
        return (
            f"Position {position} targets a command with no idempotency key. Replay "
            f"re-runs its handler and can apply side effects a second time."
        )
    if info.is_projector:
        return (
            f"Position {position} targets a projector. Replay re-runs it and can "
            f"apply its projection writes a second time."
        )
    if info.is_process_manager:
        return (
            f"Position {position} targets a process manager. Replay re-runs it and "
            f"can issue its commands a second time."
        )
    return (
        f"Position {position} targets an event handler. Replay re-runs its handler "
        f"and can apply side effects a second time."
    )


@dlq_app.command()
@handle_cli_exceptions("eventstore dlq replay")
def replay(
    position: Annotated[
        int, typer.Argument(help="Exhausted global position to replay")
    ],
    domain: Annotated[str, typer.Option(help="Domain module path")] = ".",
    subscription: Annotated[
        str | None,
        typer.Option(help="Stream category to search in"),
    ] = None,
    handler: Annotated[
        str | None,
        typer.Option(
            help="Handler (its fqn or class name) when a position is exhausted in more than one"
        ),
    ] = None,
    yes: Annotated[
        bool, typer.Option("--yes", "-y", help="Skip the confirmation prompt")
    ] = False,
) -> None:
    """Re-drive one exhausted position through its handler.

    Dispatches the failing event to its handler once. On success the command
    marks the position resolved, drops it from the exhausted list and exits 0.
    On a repeat failure the command reopens the position and exits 1. The logs
    hold the handler's reason. A running server retries a reopened position only
    after its next restart. The subscription read cursor never moves.

    Replay re-runs the handler's side effects. It names what it will re-run and
    asks for confirmation first. Replay refuses these positions:

    - A position that another replay or purge cleared while the prompt was open.
    - A command whose deadline has passed.
    - A command whose handler is no longer registered.
    """
    from protean.server.subscription.event_store_subscription import (  # noqa: PLC0415
        ReplayOutcome,
    )

    derived_domain = load_domain(domain)

    with derived_domain.domain_context():
        event_store = derived_domain.event_store

        info, failed_stream, record = _resolve_exhausted_owner(
            event_store, derived_domain, subscription, handler, position
        )

        event = _read_failing_event(event_store, record, position)
        if event is None:
            emit_usage_error(
                as_json=False,
                message=f"Could not re-read the event for exhausted position {position}.",
            )

        _unexpired_or_abort(event, position)

        print(f"[yellow]{_double_apply_line(info, event, position)}[/yellow]")
        if not yes:
            typer.confirm(f"Replay exhausted position {position}?", abort=True)

        headers = event.metadata.headers if event.metadata else None
        event_type = (headers.type if headers else None) or "unknown"
        event_id = (headers.id if headers else None) or "unknown"

        with _redrive_engine(derived_domain) as engine:
            owner_sub = _owner_subscription(engine, failed_stream)
            if owner_sub is None:
                emit_usage_error(
                    as_json=False,
                    message=f"No live subscription owns the failed stream for position {position}.",
                )
            _routable_or_abort(owner_sub, event, position)
            _unexpired_or_abort(event, position)
            _still_exhausted_or_abort(event_store, failed_stream, position)
            outcome = asyncio.run(
                owner_sub.replay_exhausted(
                    event,
                    position,
                    message_type=event_type,
                    message_id=event_id,
                    stream_name=record.data.get("stream_name"),
                    stream_position=record.data.get("stream_position"),
                    retry_count=record.data.get("retry_count", 0),
                )
            )

    if outcome == ReplayOutcome.EXPIRED:
        _expired_command_abort(position)
    if outcome == ReplayOutcome.RESOLVED:
        print(f"Replayed position {position}: handler succeeded, position resolved.")
        return
    # The non-zero exit lets a script tell a reopen from a resolution. The engine
    # logs hold the failure reason.
    print(
        f"Replayed position {position}: handler failed again, position reopened. "
        f"A running server retries it after its next restart."
    )
    raise typer.Exit(code=EXIT_FAILURE)


@dlq_app.command()
@handle_cli_exceptions("eventstore dlq purge")
def purge(
    position: Annotated[int, typer.Argument(help="Exhausted global position to purge")],
    domain: Annotated[str, typer.Option(help="Domain module path")] = ".",
    subscription: Annotated[
        str | None,
        typer.Option(help="Stream category to search in"),
    ] = None,
    handler: Annotated[
        str | None,
        typer.Option(
            help="Handler (its fqn or class name) when a position is exhausted in more than one"
        ),
    ] = None,
    yes: Annotated[
        bool, typer.Option("--yes", "-y", help="Skip the confirmation prompt")
    ] = False,
) -> None:
    """Clear an exhausted position by appending a terminal Purged marker.

    The ``failed-*`` streams are append-only. Purge keeps the record history and
    writes a ``Purged`` record after the ``Exhausted`` one. The position leaves
    the exhausted list. A later rebuild does not track it again. Purge does not
    re-run the handler, so it needs no engine. Purge re-reads the position's
    latest status right before it appends the marker. Another replay or purge
    can clear the position while the prompt is open. Purge then refuses it.
    """
    from protean.server.subscription.event_store_subscription import (  # noqa: PLC0415
        FailedPositionStatus,
        write_recovery_status_record,
    )

    derived_domain = load_domain(domain)

    with derived_domain.domain_context():
        event_store = derived_domain.event_store

        info, failed_stream, record = _resolve_exhausted_owner(
            event_store, derived_domain, subscription, handler, position
        )

        if not yes:
            typer.confirm(
                f"Purge exhausted position {position}? This appends a terminal marker; "
                f"the record history is kept.",
                abort=True,
            )

        _still_exhausted_or_abort(event_store, failed_stream, position)
        write_recovery_status_record(
            event_store,
            failed_stream,
            info.stream_category,
            derived_domain.clock.now().isoformat(),
            position,
            FailedPositionStatus.PURGED,
            retry_count=record.data.get("retry_count", 0),
            message_type=record.data.get("message_type", "unknown"),
            message_id=record.data.get("message_id", "unknown"),
            stream_name=record.data.get("stream_name"),
            stream_position=record.data.get("stream_position"),
        )

    print(f"Purged position {position}.")
