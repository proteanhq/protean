"""The ``protean dlq`` commands for the messages in the brokers' dead-letter queues."""

from __future__ import annotations

import json
from datetime import datetime
from typing import TYPE_CHECKING, Annotated

import typer
from rich import print
from rich.table import Table
from rich.text import Text

from protean.cli._helpers import handle_cli_exceptions, load_domain
from protean.port.broker import BrokerCapabilities, newest_failure_first
from protean.utils.dlq import collect_dlq_stream_brokers

if TYPE_CHECKING:
    from protean.domain import Domain
    from protean.infra.broker import Broker

# Rich's ``print`` reads square brackets in a string as markup, and wraps long lines.
# Text that comes from a message or a stream name goes through ``typer.echo`` or
# ``Text``, which print it as it is.

app = typer.Typer(no_args_is_help=True)


@app.callback()
def callback() -> None:
    """Manage dead letter queues."""


def _supports_dlq(broker: Broker) -> bool:
    return BrokerCapabilities.DEAD_LETTER_QUEUE in broker.capabilities


def _resolve_dlq_sources(
    domain: Domain, subscription: str | None
) -> list[tuple[str, Broker]]:
    """Return each DLQ stream of ``subscription``, or of every one, with its broker.

    Prints a line for each stream it leaves out because the stream's broker has no
    dead-letter queues. Aborts the command when the domain has no default broker, when
    no subscription has that stream category, or when no broker of the selected
    streams has dead-letter queues. A domain without subscriptions selects no stream,
    and its default broker decides.
    """
    default_broker = domain.brokers.get("default")
    if default_broker is None:
        print("Error: No default broker configured in domain.")
        raise typer.Abort()

    stream_brokers = collect_dlq_stream_brokers(domain, subscription)
    if subscription is not None and not stream_brokers:
        typer.echo(
            f"Error: No subscription found for stream category '{subscription}'."
        )
        raise typer.Abort()

    sources: list[tuple[str, Broker]] = []
    skipped: list[tuple[str, str]] = []
    for dlq_stream, broker_name in stream_brokers:
        broker = domain.brokers[broker_name]
        if _supports_dlq(broker):
            sources.append((dlq_stream, broker))
        else:
            skipped.append((dlq_stream, broker_name))

    if not sources and (skipped or not _supports_dlq(default_broker)):
        for name in dict.fromkeys(name for _, name in skipped) or ["default"]:
            typer.echo(f"Error: Broker '{name}' does not support dead letter queues.")
        raise typer.Abort()
    for dlq_stream, broker_name in skipped:
        typer.echo(
            f"Skipped '{dlq_stream}': broker '{broker_name}' does not support "
            "dead letter queues."
        )
    return sources


def _confirm(question: str, sources: list[tuple[str, Broker]]) -> None:
    """Ask ``question`` and abort the command unless the user agrees.

    Names each stream and its broker first when there is more than one.
    """
    if len(sources) > 1:
        for dlq_stream, broker in sources:
            typer.echo(f"DLQ stream '{dlq_stream}' on broker '{broker.name}'")
    typer.confirm(question, abort=True)


def _print_field(label: str, value: str) -> None:
    print(Text.assemble((f"{label}:".ljust(17), "bold"), value))


def _require_subscription(value: str | None) -> str:
    # Older Typer releases do not stop on a missing required option: they pass
    # ``None`` to this callback and then run the command with it. ``None`` selects
    # every DLQ stream, so the command would replay or purge all of them.
    if value is None:
        raise typer.BadParameter("give the stream category of the subscription")
    return value


def _resolve_target_stream(subscription: str) -> str:
    return subscription


def _format_time(raw: str | None) -> str:
    if not raw:
        return "-"
    try:
        return datetime.fromisoformat(raw).strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError):
        return raw


@app.command(name="list")
@handle_cli_exceptions("dlq list")
def list_dlq(
    domain: Annotated[str, typer.Option(help="Domain module path")] = ".",
    subscription: Annotated[
        str | None,
        typer.Option(help="Filter by stream category (e.g. 'shop::order')"),
    ] = None,
    limit: Annotated[
        int, typer.Option(min=1, help="Maximum number of messages to show")
    ] = 100,
) -> None:
    """List failed messages across DLQ streams."""
    derived_domain = load_domain(domain)
    with derived_domain.domain_context():
        sources = _resolve_dlq_sources(derived_domain, subscription)

        if not sources:
            print("No subscriptions found in domain.")
            return

        # Each call returns the newest entries of one stream, so the merged list is
        # sorted and limited again.
        entries = newest_failure_first(
            [
                entry
                for dlq_stream, broker in sources
                for entry in broker.dlq_list([dlq_stream], limit=limit)
            ]
        )[:limit]

        if not entries:
            print("No DLQ messages found.")
            return

        table = Table()
        table.add_column("DLQ ID", style="cyan")
        table.add_column("Subscription")
        table.add_column("Consumer Group", style="dim")
        table.add_column("Failure Reason", style="red")
        table.add_column("Failed At")
        table.add_column("Retries", justify="right")

        for entry in entries:
            table.add_row(
                entry.dlq_id[:16] + "..." if len(entry.dlq_id) > 16 else entry.dlq_id,
                Text(entry.stream),
                Text(
                    entry.consumer_group[:30] + "..."
                    if len(entry.consumer_group) > 30
                    else entry.consumer_group
                ),
                Text(entry.failure_reason),
                Text(_format_time(entry.failed_at)),
                str(entry.retry_count),
            )

        print(table)
        print(f"\n{len(entries)} DLQ message(s) found.")


@app.command()
@handle_cli_exceptions("dlq inspect")
def inspect(
    dlq_id: Annotated[str, typer.Argument(help="DLQ entry identifier")],
    domain: Annotated[str, typer.Option(help="Domain module path")] = ".",
    subscription: Annotated[
        str | None,
        typer.Option(help="Stream category to search in"),
    ] = None,
) -> None:
    """Show full details of a DLQ message."""
    derived_domain = load_domain(domain)
    with derived_domain.domain_context():
        sources = _resolve_dlq_sources(derived_domain, subscription)

        entry = None
        for dlq_stream, broker in sources:
            entry = broker.dlq_get(dlq_stream, dlq_id)
            if entry:
                break

        if not entry:
            typer.echo(f"DLQ message '{dlq_id}' not found.")
            raise typer.Abort()

        _print_field("DLQ ID", entry.dlq_id)
        _print_field("Original ID", entry.original_id)
        _print_field("Stream", entry.stream)
        _print_field("Consumer Group", entry.consumer_group)
        _print_field("DLQ Stream", entry.dlq_stream)
        _print_field("Failure Reason", entry.failure_reason)
        _print_field("Failed At", _format_time(entry.failed_at))
        _print_field("Retry Count", str(entry.retry_count))
        print("\n[bold]Payload:[/bold]")
        display_payload = {
            k: v for k, v in entry.payload.items() if k != "_dlq_metadata"
        }
        typer.echo(json.dumps(display_payload, indent=2, default=str))


@app.command()
@handle_cli_exceptions("dlq replay")
def replay(
    dlq_id: Annotated[str, typer.Argument(help="DLQ entry identifier to replay")],
    domain: Annotated[str, typer.Option(help="Domain module path")] = ".",
    subscription: Annotated[
        str | None,
        typer.Option(help="Stream category to search in"),
    ] = None,
) -> None:
    """Replay a single DLQ message back to its original stream."""
    derived_domain = load_domain(domain)
    with derived_domain.domain_context():
        sources = _resolve_dlq_sources(derived_domain, subscription)

        for dlq_stream, broker in sources:
            entry = broker.dlq_get(dlq_stream, dlq_id)
            if entry:
                target_stream = entry.stream
                success = broker.dlq_replay(dlq_stream, dlq_id, target_stream)
                if not success:
                    typer.echo(f"Failed to replay message '{dlq_id}'.")
                    raise typer.Abort()
                typer.echo(f"Replayed message '{dlq_id}' to stream '{target_stream}'.")
                return

        typer.echo(f"DLQ message '{dlq_id}' not found.")
        raise typer.Abort()


@app.command(name="replay-all")
@handle_cli_exceptions("dlq replay-all")
def replay_all(
    subscription: Annotated[
        str,
        typer.Option(help="Stream category (required)", callback=_require_subscription),
    ],
    domain: Annotated[str, typer.Option(help="Domain module path")] = ".",
    yes: Annotated[
        bool, typer.Option("--yes", "-y", help="Skip confirmation prompt")
    ] = False,
) -> None:
    """Replay all DLQ messages for a subscription back to their original stream."""
    derived_domain = load_domain(domain)
    with derived_domain.domain_context():
        sources = _resolve_dlq_sources(derived_domain, subscription)
        target_stream = _resolve_target_stream(subscription)

        if not yes:
            _confirm(
                f"Replay all DLQ messages for subscription '{subscription}'?", sources
            )

        total = 0
        for dlq_stream, broker in sources:
            count = broker.dlq_replay_all(dlq_stream, target_stream)
            total += count
            # A later stream can fail, so each finished stream is reported at once.
            if len(sources) > 1:
                typer.echo(
                    f"Replayed {count} message(s) from '{dlq_stream}' "
                    f"on broker '{broker.name}'."
                )

        typer.echo(f"Replayed {total} message(s) to stream '{target_stream}'.")


@app.command()
@handle_cli_exceptions("dlq purge")
def purge(
    subscription: Annotated[
        str,
        typer.Option(help="Stream category (required)", callback=_require_subscription),
    ],
    domain: Annotated[str, typer.Option(help="Domain module path")] = ".",
    yes: Annotated[
        bool, typer.Option("--yes", "-y", help="Skip confirmation prompt")
    ] = False,
) -> None:
    """Purge all DLQ messages for a subscription."""
    derived_domain = load_domain(domain)
    with derived_domain.domain_context():
        sources = _resolve_dlq_sources(derived_domain, subscription)

        if not yes:
            _confirm(
                f"Purge all DLQ messages for subscription '{subscription}'? "
                "This cannot be undone.",
                sources,
            )

        total = 0
        for dlq_stream, broker in sources:
            count = broker.dlq_purge(dlq_stream)
            total += count
            # A later stream can fail, so each finished stream is reported at once.
            if len(sources) > 1:
                typer.echo(
                    f"Purged {count} message(s) from '{dlq_stream}' "
                    f"on broker '{broker.name}'."
                )

        print(f"Purged {total} message(s) from DLQ.")
