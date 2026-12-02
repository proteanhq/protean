"""Run the script on ``docs/patterns/moving-between-event-stores.md``.

The source is a SQL event store in a file database, and the target is the
memory event store. The source holds two aggregates' events, a command, a
snapshot, and one subscription's position, failed and recovery streams.
"""

from collections import defaultdict
from typing import Any
from uuid import uuid4

import pytest

from protean import Domain, apply, handle
from protean.fields import Float, Identifier
from protean.utils.eventing import MessageType
from tests.docs.support import load_example

pytestmark = pytest.mark.no_test_domain

POSITION_STREAM = "position-app.handlers.Ledger-bank::account"
FAILED_STREAM = "failed-app.handlers.Ledger-bank::account"
RECOVERY_STREAM = "recovery-checkpoint-app.handlers.Ledger-bank::account"


@pytest.fixture
def script():
    return load_example("patterns/moving-between-event-stores/copy_event_store.py")


def _subscription_metadata(stream: str, message_type: str) -> dict[str, Any]:
    return {
        "headers": {"id": str(uuid4()), "type": message_type, "stream": stream},
        "domain": {
            "kind": MessageType.READ_POSITION.value,
            "origin_stream": "bank::account",
        },
    }


def _source(tmp_path) -> Domain:
    domain = Domain(
        name="Bank",
        config={
            "event_store": {
                "provider": "sql",
                "database_uri": f"sqlite:///{tmp_path / 'events.db'}",
            }
        },
    )

    @domain.event(part_of="Account")
    class Opened:
        account_id = Identifier(required=True)

    @domain.event(part_of="Account")
    class Deposited:
        amount = Float(required=True)

    @domain.aggregate(event_sourced=True)
    class Account:
        balance = Float(default=0.0)

        @apply
        def opened(self, event: Opened) -> None:
            self.balance = 0.0

        @apply
        def deposited(self, event: Deposited) -> None:
            self.balance += event.amount

    @domain.command(part_of="Account")
    class Close:
        account_id = Identifier(required=True)

    @domain.command_handler(part_of="Account")
    class AccountCommands:
        @handle(Close)
        def close(self, command: Close) -> None:
            pass

    domain.init(traverse=False)
    with domain.domain_context():
        domain.event_store._adapter.create_schema()
        for account_id, deposits in (("acc-1", [10.0, 15.0]), ("acc-2", [5.0])):
            account = Account(id=account_id)
            account.raise_(Opened(account_id=account_id))
            for amount in deposits:
                account.raise_(Deposited(amount=amount))
            domain.repository_for(Account).add(account)
        domain.process(Close(account_id="acc-2"), asynchronous=True)
        assert domain.event_store.create_snapshot(Account, "acc-1")

        store = domain.event_store
        for position in (3, 5):
            store._write_message(
                POSITION_STREAM,
                "Read",
                {"position": position},
                _subscription_metadata(POSITION_STREAM, "Read"),
            )
        store._write_message(
            FAILED_STREAM,
            "Failed",
            {"position": 2},
            _subscription_metadata(FAILED_STREAM, "Failed"),
        )
        store._write_message(
            RECOVERY_STREAM,
            "Checkpoint",
            {"watermark": 1, "unresolved": {}},
            _subscription_metadata(RECOVERY_STREAM, "Checkpoint"),
        )
    return domain


def _streams(domain: Domain) -> dict[str, list[tuple[Any, ...]]]:
    """Return each stream's messages as (position, type, data, message id)."""
    streams: dict[str, list[tuple[Any, ...]]] = defaultdict(list)
    with domain.domain_context():
        for message in domain.event_store.read_all("$all"):
            headers = message.metadata.headers
            streams[headers.stream].append(
                (
                    message.metadata.event_store.position,
                    headers.type,
                    message.data,
                    headers.id,
                )
            )
    return dict(streams)


@pytest.fixture
def moved(script, tmp_path):
    source = _source(tmp_path)
    target = Domain(name="Bank")
    target.init(traverse=False)
    end = script.move_event_store(source, target)
    yield source, target, end
    with source.domain_context():
        source.event_store._adapter.drop_schema()
    source.event_store.close()


def test_every_event_and_command_keeps_its_stream_position(moved):
    source, target, _ = moved
    expected = {
        stream: messages
        for stream, messages in _streams(source).items()
        if not stream.startswith(("position-", "failed-", "recovery-"))
    }
    copied = {
        stream: messages
        for stream, messages in _streams(target).items()
        if not stream.startswith("position-")
    }

    events, commands = sorted(expected)[:2], sorted(expected)[2:]
    assert events == ["bank::account-acc-1", "bank::account-acc-2"]
    assert len(commands) == 1 and commands[0].startswith("bank::account:command-")
    assert copied == expected


def test_snapshots_and_failed_and_recovery_streams_stay_behind(moved):
    _, target, _ = moved
    with target.domain_context():
        rows = target.event_store._get_all_messages(0, 1000)

    assert rows
    assert "SNAPSHOT" not in {row["type"] for row in rows}
    assert not {row["stream_name"] for row in rows} & {FAILED_STREAM, RECOVERY_STREAM}


def test_each_subscription_resumes_after_the_last_copied_message(moved):
    _, target, end = moved
    copied = sum(len(messages) for messages in _streams(target).values()) - 1

    assert end == copied == 6
    assert _streams(target)[POSITION_STREAM] == [
        (0, "Read", {"position": 6}, _streams(target)[POSITION_STREAM][0][3])
    ]
