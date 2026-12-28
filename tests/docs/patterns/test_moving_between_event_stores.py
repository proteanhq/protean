"""Run the script on ``docs/patterns/moving-between-event-stores.md``.

The source and the target are SQL event stores, each in its own file
database. The source holds two aggregates' events, a command, a snapshot,
two subscriptions' position streams, and one subscription's failed and
recovery streams. The target numbers its messages from global position 2.
"""

from collections import defaultdict
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text

from protean import Aggregate, Command, CommandHandler, Domain, Event, apply, handle
from protean.exceptions import ExpectedVersionError, ObjectNotFoundError
from protean.fields import Float, Identifier
from protean.utils.eventing import MessageType
from tests.docs.support import load_example

pytestmark = pytest.mark.no_test_domain

LEDGER_POSITIONS = "position-app.handlers.Ledger-bank::account"
COMMAND_POSITIONS = "position-app.handlers.AccountCommands-bank::account:command"
FAILED_STREAM = "failed-app.handlers.Ledger-bank::account"
RECOVERY_STREAM = "recovery-checkpoint-app.handlers.Ledger-bank::account"


@pytest.fixture
def script():
    return load_example("patterns/moving-between-event-stores/copy_event_store.py")


def _subscription_metadata(stream: str, message_type: str, origin: str) -> dict:
    return {
        "headers": {"id": str(uuid4()), "type": message_type, "stream": stream},
        "domain": {
            "kind": MessageType.READ_POSITION.value,
            "origin_stream": origin,
        },
    }


def _bank(name: str, uri: str) -> tuple[Domain, SimpleNamespace]:
    """Return a domain on a SQL event store at ``uri``, and its elements."""
    domain = Domain(
        name=name, config={"event_store": {"provider": "sql", "database_uri": uri}}
    )

    class Opened(Event, part_of="Account"):
        account_id = Identifier(required=True)

    domain.register(Opened)

    class Deposited(Event, part_of="Account"):
        amount = Float(required=True)

    domain.register(Deposited)

    class Account(Aggregate, event_sourced=True):
        balance = Float(default=0.0)

        @apply
        def opened(self, event: Opened) -> None:
            self.id = event.account_id

        @apply
        def deposited(self, event: Deposited) -> None:
            self.balance += event.amount

    domain.register(Account)

    class Close(Command, part_of="Account"):
        account_id = Identifier(required=True)

    domain.register(Close)

    class AccountCommands(CommandHandler, part_of="Account"):
        @handle(Close)
        def close(self, command: Close) -> None:
            pass

    domain.register(AccountCommands)

    domain.init(traverse=False)
    with domain.domain_context():
        domain.event_store._adapter.create_schema()
    return domain, SimpleNamespace(
        Account=Account, Opened=Opened, Deposited=Deposited, Close=Close
    )


def _write_source(domain: Domain, bank: SimpleNamespace, ledger_position: int) -> None:
    """Write global positions 1 to 6, then the subscriptions' own streams.

    ``bank::account`` ends at global position 5 and ``bank::account:command``
    at 6. The command subscription has caught up, and the ledger subscription
    stopped at ``ledger_position``.
    """
    with domain.domain_context():
        for account_id, deposits in (("acc-1", [10.0, 15.0]), ("acc-2", [5.0])):
            account = bank.Account(id=account_id)
            account.raise_(bank.Opened(account_id=account_id))
            for amount in deposits:
                account.raise_(bank.Deposited(amount=amount))
            domain.repository_for(bank.Account).add(account)
        domain.process(bank.Close(account_id="acc-2"), asynchronous=True)
        assert domain.event_store.create_snapshot(bank.Account, "acc-1")

        store = domain.event_store
        for stream, origin, positions in (
            (LEDGER_POSITIONS, "bank::account", (3, ledger_position)),
            (COMMAND_POSITIONS, "bank::account:command", (6,)),
        ):
            for position in positions:
                store._write_message(
                    stream,
                    "Read",
                    {"position": position},
                    _subscription_metadata(stream, "Read", origin),
                )
        store._write_message(
            FAILED_STREAM,
            "Failed",
            {"position": 2},
            _subscription_metadata(FAILED_STREAM, "Failed", "bank::account"),
        )
        store._write_message(
            RECOVERY_STREAM,
            "Checkpoint",
            {"watermark": 1, "unresolved": {}},
            _subscription_metadata(RECOVERY_STREAM, "Checkpoint", "bank::account"),
        )


def _leave_a_gap(domain: Domain, uri: str) -> None:
    """Use up global position 1 in ``domain``'s store and leave it empty."""
    with domain.domain_context():
        domain.event_store._write_message("seed-1", "Seeded", {}, {})
    engine = create_engine(uri)
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM messages"))
    engine.dispose()


def _streams(domain: Domain) -> dict[str, list[tuple[Any, ...]]]:
    """Return each stream's messages as (position, type, data, id, time)."""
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
                    headers.time,
                )
            )
    return dict(streams)


@pytest.fixture
def stores(tmp_path):
    domains = []

    def make(ledger_position: int = 5) -> tuple[Domain, Domain, type]:
        source, source_bank = _bank("Bank", f"sqlite:///{tmp_path / 'source.db'}")
        domains.append(source)
        _write_source(source, source_bank, ledger_position)
        target_uri = f"sqlite:///{tmp_path / 'target.db'}"
        target, target_bank = _bank("Bank", target_uri)
        domains.append(target)
        _leave_a_gap(target, target_uri)
        return source, target, target_bank.Account

    yield make
    for domain in domains:
        with domain.domain_context():
            domain.event_store._adapter.drop_schema()
        domain.event_store.close()


@pytest.fixture
def moved(script, stores):
    source, target, account_cls = stores()
    end = script.move_event_store(source, target)
    return source, target, account_cls, end


@pytest.fixture
def moved_at(script, stores):
    source, target, account_cls = stores()
    before_move = datetime.now(UTC)
    script.move_event_store(source, target)
    return target, account_cls, before_move


def test_every_event_and_command_keeps_its_stream_position(moved):
    source, target, _, _ = moved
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


def test_a_copied_aggregate_loads_from_the_new_store(moved):
    _, target, account_cls, _ = moved
    with target.domain_context():
        account = target.repository_for(account_cls).get("acc-1")

    assert account.balance == 25.0
    assert account._version == 2


def test_a_temporal_query_on_the_new_store_sees_the_events_at_the_move(moved_at):
    target, account_cls, before_move = moved_at
    with target.domain_context():
        repository = target.repository_for(account_cls)
        with pytest.raises(ObjectNotFoundError):
            repository.get("acc-1", as_of=before_move)
        account = repository.get("acc-1", as_of=datetime.now(UTC))

    assert account.balance == 25.0


def test_failed_and_recovery_streams_stay_behind(moved):
    _, target, _, _ = moved
    streams = _streams(target)

    assert streams
    assert not set(streams) & {FAILED_STREAM, RECOVERY_STREAM}


def test_each_subscription_resumes_after_the_last_copied_message(moved):
    source, target, _, end = moved
    streams = _streams(target)
    copied = sum(
        len(messages)
        for stream, messages in streams.items()
        if not stream.startswith("position-")
    )

    # The target's first message sits at global position 2, so the end is
    # one past the count of copied messages.
    assert (copied, end) == (6, 7)
    for stream in (LEDGER_POSITIONS, COMMAND_POSITIONS):
        [(position, message_type, data, message_id, _)] = streams[stream]
        assert (position, message_type, data) == (0, "Read", {"position": 7})
        assert message_id not in {message[3] for message in _streams(source)[stream]}


def test_a_lagging_subscription_stops_the_move_before_any_write(script, stores):
    source, target, _ = stores(ledger_position=4)

    with pytest.raises(RuntimeError, match=f"{LEDGER_POSITIONS} stopped at .* 4"):
        script.move_event_store(source, target)
    assert _streams(target) == {}


def test_a_single_stream_subscription_stops_the_move_before_any_write(script, stores):
    source, target, _ = stores()
    stream = "position-app.handlers.Statement-bank::account-acc-1"
    with source.domain_context():
        source.event_store._write_message(
            stream,
            "Read",
            {"position": 1},
            _subscription_metadata(stream, "Read", "bank::account-acc-1"),
        )

    with pytest.raises(RuntimeError, match="reads the single stream"):
        script.move_event_store(source, target)
    assert _streams(target) == {}


def test_a_target_stream_that_holds_a_message_stops_the_copy(script, stores):
    source, target, _ = stores()
    with target.domain_context():
        target.event_store._write_message("bank::account-acc-1", "Opened", {}, {})

    with pytest.raises(ExpectedVersionError):
        script.move_event_store(source, target)
