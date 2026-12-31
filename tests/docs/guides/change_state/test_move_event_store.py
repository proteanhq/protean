"""Run the script on ``docs/guides/change-state/move-event-store.md``.

The source and the target are SQL event stores, each in its own file
database. The source holds two aggregates' events, a command, a snapshot,
two subscriptions' position streams, and one subscription's failed and
recovery streams. The target numbers its messages from global position 2.
"""

import json
import re
import shutil
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    apply,
    handle,
)
from protean.exceptions import ExpectedVersionError, ObjectNotFoundError
from protean.server import Engine
from protean.server.subscription_status import collect_subscription_statuses
from protean.utils import fqn
from protean.utils.eventing import MessageType
from tests.docs.support import (
    domain_from_config,
    imported_project,
    load_example,
    run_shell_section,
)
from tests.shared import MESSAGE_DB_URI, reset_message_db

pytestmark = pytest.mark.no_test_domain

COMMANDS = "guides/change-state/move-event-store/commands.sh"
NEW_STORE = "guides/change-state/move-event-store/new_store.toml"
MY_APP = Path(__file__).parent / "move_event_store_app" / "my_app.py"

LEDGER_POSITIONS = "position-app.handlers.Ledger-bank::account"
COMMAND_POSITIONS = "position-app.handlers.AccountCommands-bank::account:command"
FAILED_STREAM = "failed-app.handlers.Ledger-bank::account"
RECOVERY_STREAM = "recovery-checkpoint-app.handlers.Ledger-bank::account"


@pytest.fixture
def script():
    return load_example("guides/change-state/move-event-store/copy_event_store.py")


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
        account_id: str

    domain.register(Opened)

    class Deposited(Event, part_of="Account"):
        amount: float

    domain.register(Deposited)

    class Account(Aggregate, event_sourced=True):
        balance: float = 0.0

        @apply
        def opened(self, event: Opened) -> None:
            self.id = event.account_id

        @apply
        def deposited(self, event: Deposited) -> None:
            self.balance += event.amount

    domain.register(Account)

    class Close(Command, part_of="Account"):
        account_id: str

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


def _record_failure(domain: Domain, status: str, position: int) -> None:
    domain.event_store._write_message(
        FAILED_STREAM,
        status,
        {"position": position},
        _subscription_metadata(FAILED_STREAM, status, "bank::account"),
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
        for status in ("Failed", "Resolved"):
            _record_failure(domain, status, position=2)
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


@pytest.mark.parametrize("status", ["Failed", "Exhausted", "Unknown"])
def test_a_failed_message_stops_the_move_before_any_write(script, stores, status):
    source, target, _ = stores()
    with source.domain_context():
        _record_failure(source, status, position=4)

    with pytest.raises(RuntimeError, match=f"{FAILED_STREAM} holds .* 4"):
        script.move_event_store(source, target)
    assert _streams(target) == {}


def test_a_purged_message_does_not_stop_the_move(script, stores):
    source, target, _ = stores()
    with source.domain_context():
        for status in ("Failed", "Exhausted", "Purged"):
            _record_failure(source, status, position=4)

    assert script.move_event_store(source, target) == 7


def test_a_subscription_to_all_moves_when_only_position_records_follow(script, stores):
    source, target, _ = stores()
    stream = "position-app.handlers.Everything-$all"
    with source.domain_context():
        source.event_store._write_message(
            stream,
            "Read",
            {"position": 6},
            _subscription_metadata(stream, "Read", "$all"),
        )
        assert source.event_store.category_head_position("$all") > 6

    script.move_event_store(source, target)

    assert [message[2] for message in _streams(target)[stream]] == [{"position": 7}]


@pytest.fixture
def filtered(tmp_path):
    """Return a shop whose ``Notify`` handler takes only orders placed by a cart.

    ``Notify`` has caught up, and the last event in its stream has no cart as
    its source. ``NotifyFromAll`` applies the same filter to ``$all``.
    """
    uri = f"sqlite:///{tmp_path / 'filtered.db'}"
    domain = Domain(
        name="Shop", config={"event_store": {"provider": "sql", "database_uri": uri}}
    )

    class CheckedOut(Event, part_of="Cart"):
        order_id: str

    domain.register(CheckedOut)

    class Cart(Aggregate):
        is_open: bool = True

    domain.register(Cart)

    class Placed(Event, part_of="Order"):
        order_id: str

    domain.register(Placed)

    class Order(Aggregate):
        is_open: bool = True

    domain.register(Order)

    class Place(Command, part_of="Order"):
        order_id: str

    domain.register(Place)

    def place_order(order_id: str) -> None:
        order = Order(id=order_id)
        order.raise_(Placed(order_id=order_id))
        domain.repository_for(Order).add(order)

    class OrderCommands(CommandHandler, part_of="Order"):
        @handle(Place)
        def place(self, command: Place) -> None:
            place_order(command.order_id)

    domain.register(OrderCommands)

    class PlaceOnCheckout(EventHandler, part_of="Cart"):
        @handle(CheckedOut)
        def place(self, event: CheckedOut) -> None:
            domain.process(Place(order_id=event.order_id), asynchronous=False)

    domain.register(PlaceOnCheckout)

    seen: list[str] = []

    class Notify(EventHandler, part_of="Order", source_stream="cart"):
        @handle(Placed)
        def notify(self, event: Placed) -> None:
            seen.append(event.order_id)

    domain.register(Notify)

    class NotifyFromAll(EventHandler, stream_category="$all", source_stream="cart"):
        @handle(Placed)
        def notify(self, event: Placed) -> None:
            pass

    domain.register(NotifyFromAll)

    domain.init(traverse=False)
    with domain.domain_context():
        domain.event_store._adapter.create_schema()
        cart = Cart()
        cart.raise_(CheckedOut(order_id="from-cart"))
        domain.repository_for(Cart).add(cart)
        Engine(domain, test_mode=True).run()
        place_order("by-phone")
        Engine(domain, test_mode=True).run()
    assert seen == ["from-cart"]

    yield domain, f"position-{fqn(Notify)}-shop::order"
    with domain.domain_context():
        domain.event_store._adapter.drop_schema()
    domain.event_store.close()


def test_a_named_source_stream_lets_a_filtered_subscription_move(script, filtered):
    domain, stream = filtered
    [notify] = [
        status
        for status in collect_subscription_statuses(domain)
        if status.handler_name == "Notify"
    ]
    assert notify.lag > 0
    with pytest.raises(RuntimeError, match=re.escape(stream)):
        script.read_positions(domain)

    script.SOURCE_STREAMS[stream] = "shop::cart"

    assert stream in script.read_positions(domain)


def test_a_filtered_subscription_to_all_moves_past_other_sources(script, filtered):
    domain, stream = filtered
    script.SOURCE_STREAMS[stream] = "shop::cart"

    positions = script.read_positions(domain)

    [from_all] = [name for name in positions if name.endswith("-$all")]
    last_order = max(
        message.metadata.event_store.global_position
        for message in domain.event_store.read_all("shop::order")
    )
    assert positions[from_all]["data"]["position"] >= last_order


def test_a_lag_on_the_named_source_stream_stops_the_move(script, filtered):
    domain, stream = filtered
    script.SOURCE_STREAMS[stream] = "shop::cart"
    with domain.domain_context():
        domain.event_store._write_message(
            stream,
            "Read",
            {"position": 0},
            _subscription_metadata(stream, "Read", "shop::order"),
        )

    with pytest.raises(RuntimeError, match=re.escape(stream)):
        script.read_positions(domain)


def test_a_source_stream_without_the_domain_prefix_stops_the_move(script, filtered):
    domain, stream = filtered
    script.SOURCE_STREAMS[stream] = "cart"

    with pytest.raises(ValueError, match=re.escape(stream)):
        script.read_positions(domain)


def test_a_target_stream_that_holds_a_message_stops_the_copy(script, stores):
    source, target, _ = stores()
    with target.domain_context():
        target.event_store._write_message("bank::account-acc-1", "Opened", {}, {})

    with pytest.raises(ExpectedVersionError):
        script.move_event_store(source, target)


def _use_sql_store(folder: Path, uri: str) -> None:
    (folder / "domain.toml").write_text(
        f'[event_store]\nprovider = "sql"\ndatabase_uri = "{uri}"\n', encoding="utf-8"
    )


def _run(section: str, folder: Path, *extra: str) -> str:
    result = run_shell_section(COMMANDS, section, folder, *extra)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def _lags(folder: Path) -> list[int]:
    status = json.loads(_run("lag", folder, "--json"))
    return [
        subscription["lag"]
        for subscription in status["data"]["subscriptions"]
        if subscription["subscription_type"] == "event_store"
    ]


def _open_account(app, account_id: str) -> None:
    account = app.Account(id=account_id)
    account.raise_(app.Opened(account_id=account_id))
    app.domain.repository_for(app.Account).add(account)


@pytest.fixture
def old_app(tmp_path):
    """Return a folder that holds ``my_app`` on a SQLite store, and its URI."""
    shutil.copy(MY_APP, tmp_path)
    uri = f"sqlite:///{tmp_path / 'old.db'}"
    _use_sql_store(tmp_path, uri)
    _run("tables", tmp_path)
    return tmp_path, uri


def test_the_commands_move_an_application_in_the_order_the_page_gives(script, old_app):
    folder, old_uri = old_app
    with imported_project("my_app", folder) as app:
        _open_account(app, "acc-1")
    [lag] = _lags(folder)
    assert lag > 0
    with imported_project("my_app", folder) as app:
        Engine(app.domain, test_mode=True).run()

    assert _run("dead_letters", folder).strip() == "No exhausted positions."
    assert _lags(folder) == [0]

    new_uri = f"sqlite:///{folder / 'new.db'}"
    _use_sql_store(folder, new_uri)
    _run("tables", folder)
    script.move_my_app(
        {"provider": "sql", "database_uri": old_uri},
        {"provider": "sql", "database_uri": new_uri},
    )

    assert _lags(folder) == [0]
    assert "Account: 1 snapshot(s)" in _run("snapshots", folder)
    with imported_project("my_app", folder) as app:
        assert app.domain.repository_for(app.Account).get("acc-1").is_open is True


def test_the_ddl_command_prints_the_tables_of_the_configured_store(old_app):
    folder, _ = old_app
    ddl = _run("ddl", folder)

    assert "CREATE TABLE messages" in ddl
    assert "CREATE TABLE snapshots" in ddl


def test_the_new_store_configuration_names_message_db(tmp_path):
    domain = domain_from_config(NEW_STORE, tmp_path)

    assert domain.config["event_store"] == {
        "provider": "message_db",
        "database_uri": "postgresql://message_store@localhost:5433/message_store",
    }


@pytest.fixture
def clean_message_db():
    reset_message_db()
    yield
    reset_message_db()


@pytest.mark.message_db
def test_the_run_shown_moves_a_sqlite_store_to_message_db(
    script, stores, tmp_path, clean_message_db
):
    source, _, _ = stores()
    end = script.move_sqlite_to_message_db(
        f"sqlite:///{tmp_path / 'source.db'}", MESSAGE_DB_URI
    )

    target = Domain(
        name="Copied",
        config={
            "event_store": {"provider": "message_db", "database_uri": MESSAGE_DB_URI}
        },
    )
    target.init(traverse=False)
    copied, original = _streams(target), _streams(source)
    target.close()

    assert end == 6
    assert copied["bank::account-acc-1"] == original["bank::account-acc-1"]
    assert copied["bank::account-acc-2"] == original["bank::account-acc-2"]
    [(position, message_type, data, _, _)] = copied[LEDGER_POSITIONS]
    assert (position, message_type, data) == (0, "Read", {"position": 6})
