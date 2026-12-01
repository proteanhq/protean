"""``protean eventstore prune`` on a SQL event store, with real subscription records."""

import asyncio
import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, text
from typer.testing import CliRunner

from protean import Domain
from protean.cli import app
from protean.cli import eventstore as eventstore_cli
from protean.core.aggregate import BaseAggregate, apply
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.core.unit_of_work import UnitOfWork
from protean.fields import Identifier, String
from protean.server import Engine
from protean.server.subscription.event_store_subscription import (
    EventStoreSubscription,
)
from protean.utils import fqn
from protean.utils.dlq import exhausted_records, failed_positions_stream
from protean.utils.mixins import handle
from tests.shared import POSTGRES_URI

runner = CliRunner()

WIDE = {"COLUMNS": "200"}

# The name holds the process id, so two test runs on one database do not drop
# each other's tables.
PG_SCHEMA = f"protean_cli_eventstore_prune_{os.getpid()}"

BACKENDS = [
    pytest.param("sqlite", marks=pytest.mark.sqlite),
    pytest.param("postgresql", marks=pytest.mark.postgresql),
]

# Past every global position the tests write.
READ_ALL = 1_000_000


class Registered(BaseEvent):
    user_id = Identifier(required=True)
    name = String()


class Renamed(BaseEvent):
    user_id = Identifier(required=True)
    name = String()


class User(BaseAggregate):
    name = String()

    @apply
    def on_registered(self, event: Registered) -> None:
        self.id = event.user_id
        self.name = event.name

    @apply
    def on_renamed(self, event: Renamed) -> None:
        self.name = event.name


class Noted(BaseEvent):
    account_id = Identifier(required=True)


class Account(BaseAggregate):
    @apply
    def on_noted(self, event: Noted) -> None:
        self.id = event.account_id


class Listener(BaseEventHandler):
    @handle(Registered)
    def on_registered(self, event: Registered) -> None:
        pass


class FailingListener(BaseEventHandler):
    @handle(Renamed)
    def on_renamed(self, event: Renamed) -> None:
        raise RuntimeError("boom")


@pytest.fixture(params=BACKENDS)
def backend(request: pytest.FixtureRequest) -> str:
    return request.param


def _pg_schema(statement: str) -> None:
    engine = create_engine(POSTGRES_URI)
    try:
        with engine.begin() as conn:
            conn.execute(text(statement))
    finally:
        engine.dispose()


@pytest.fixture
def make_domain(backend: str, tmp_path: Path) -> Iterator[Callable[..., Domain]]:
    """Build a domain on a SQL event store, with ``User`` and ``Account`` registered.

    Each event handler passed in is registered on ``User``. The domain's
    context stays active until the test ends.
    """
    made: list[tuple[Domain, Any]] = []

    def make(*handlers: type[BaseEventHandler]) -> Domain:
        if backend == "postgresql":
            _pg_schema(f'CREATE SCHEMA IF NOT EXISTS "{PG_SCHEMA}"')
            store = {
                "provider": "sql",
                "database_uri": POSTGRES_URI,
                "schema": PG_SCHEMA,
            }
        else:
            store = {
                "provider": "sql",
                "database_uri": f"sqlite:///{tmp_path / 'e.db'}",
            }
        domain = Domain(root_path=str(tmp_path), name="PruneCli")
        domain.config["event_store"] = store
        # The subscriptions in the tests handle the events, not the commit.
        domain.config["event_processing"] = "async"
        # The tests write their snapshots themselves.
        domain.config["snapshot_threshold"] = 1000
        domain.register(User, event_sourced=True)
        domain.register(Registered, part_of=User)
        domain.register(Renamed, part_of=User)
        domain.register(Account, event_sourced=True)
        domain.register(Noted, part_of=Account)
        for handler in handlers:
            domain.register(handler, part_of=User)
        domain.init(traverse=False)
        context = domain.domain_context()
        context.push()
        domain.event_store._require_adapter().create_schema()
        made.append((domain, context))
        return domain

    yield make

    for domain, context in made:
        context.pop()
        domain.event_store._require_adapter().close()
    if made and backend == "postgresql":
        _pg_schema(f'DROP SCHEMA IF EXISTS "{PG_SCHEMA}" CASCADE')


def _invoke(domain: Domain, *args: str, input: str | None = None):
    with patch("protean.cli.eventstore.load_domain", return_value=domain):
        return runner.invoke(app, ["eventstore", "prune", *args], input=input, env=WIDE)


def write_user(domain: Domain, renames: int = 9) -> None:
    """Write user ``1``'s ``Registered`` event and ``renames`` ``Renamed`` events."""
    with UnitOfWork():
        user = User(id="1")
        user.raise_(Registered(user_id="1", name="name-0"))
        for index in range(1, renames + 1):
            user.raise_(Renamed(user_id="1", name=f"name-{index}"))
        domain.repository_for(User).add(user)


def write_account(domain: Domain, notes: int) -> None:
    with UnitOfWork():
        account = Account(id="1")
        for _ in range(notes):
            account.raise_(Noted(account_id="1"))
        domain.repository_for(Account).add(account)


def snapshot_user(domain: Domain, version: int) -> None:
    user = domain.event_store.load_aggregate(User, "1", at_version=version)
    domain.event_store._require_adapter().write_message(
        f"{User.meta_.stream_category}:snapshot-1", "SNAPSHOT", user.to_dict()
    )


def user_stream() -> str:
    return f"{User.meta_.stream_category}-1"


def account_stream() -> str:
    return f"{Account.meta_.stream_category}-1"


def stream_positions(domain: Domain, stream: str) -> list[int]:
    rows = domain.event_store._require_adapter().get_stream_messages(stream)
    return [row["position"] for row in rows]


def global_position(domain: Domain, stream: str, position: int) -> int:
    rows = domain.event_store._require_adapter().get_stream_messages(stream)
    return next(row["global_position"] for row in rows if row["position"] == position)


def run_subscription(
    domain: Domain,
    handler_cls: type[BaseEventHandler],
    action: Callable[[EventStoreSubscription], Any],
) -> None:
    """Run ``action`` on ``handler_cls``'s subscription to ``User`` events."""
    engine = Engine(domain=domain, test_mode=False)
    subscription = EventStoreSubscription(
        engine,
        User.meta_.stream_category,
        handler_cls,
        messages_per_tick=10,
        position_update_interval=1,
        max_retries=2,
        enable_recovery=True,
        recovery_interval_seconds=0,
        retry_delay_seconds=0,
    )
    try:
        asyncio.run(action(subscription))
    finally:
        engine.loop.close()


def store_position(
    domain: Domain, handler_cls: type[BaseEventHandler], position: int
) -> None:
    async def write(subscription: EventStoreSubscription) -> None:
        await subscription.write_position(position)

    run_subscription(domain, handler_cls, write)


def exhaust(domain: Domain, handler_cls: type[BaseEventHandler], position: int) -> int:
    """Fail ``handler_cls`` on user ``1``'s event at ``position`` until it is Exhausted.

    Returns the event's global position.
    """
    message = domain.event_store.read(user_stream(), position=position, limit=1)[0]

    async def drive(subscription: EventStoreSubscription) -> None:
        await subscription.process_batch([message])
        for _ in range(subscription.max_retries + 1):
            await subscription.run_recovery_pass()

    run_subscription(domain, handler_cls, drive)
    return global_position(domain, user_stream(), position)


def output(result) -> str:
    return " ".join(result.output.split())


@pytest.mark.no_test_domain
def test_a_memory_event_store_exits_2_and_names_the_sql_provider(tmp_path):
    domain = Domain(root_path=str(tmp_path), name="PruneCli")
    domain.config["event_store"] = {"provider": "memory"}
    domain.init(traverse=False)

    result = _invoke(domain, "--yes")

    assert result.exit_code == 2
    assert "applies to the 'sql' event store provider only" in output(result)
    assert "Events to delete" not in result.output


@pytest.mark.no_test_domain
class TestConfirmation:
    def test_yes_deletes_the_covered_events_and_prints_the_counts(self, make_domain):
        domain = make_domain()
        write_user(domain)
        snapshot_user(domain, 5)
        category = User.meta_.stream_category

        result = _invoke(domain, "--yes")

        assert result.exit_code == 0, result.output
        assert output(result) == (
            f"Events to delete: {category}: 6 Total: 6 "
            "Once these events are deleted, a load of a pruned stream raises "
            "ObjectNotFoundError for an at_version below its snapshot, or an "
            "as_of before its first kept event. "
            f"Deleted events: {category}: 6 Total: 6"
        )
        assert stream_positions(domain, user_stream()) == [6, 7, 8, 9]

    def test_answering_no_deletes_nothing(self, make_domain):
        domain = make_domain()
        write_user(domain)
        snapshot_user(domain, 5)

        result = _invoke(domain, input="n\n")

        assert result.exit_code == 1
        assert "Delete these events? [y/N]: n" in result.output
        assert "Deleted events" not in result.output
        assert stream_positions(domain, user_stream()) == list(range(10))

    def test_answering_yes_deletes(self, make_domain):
        domain = make_domain()
        write_user(domain)
        snapshot_user(domain, 5)

        result = _invoke(domain, input="y\n")

        assert result.exit_code == 0, result.output
        assert stream_positions(domain, user_stream()) == [6, 7, 8, 9]

    def test_a_dry_run_prints_the_counts_and_deletes_nothing(self, make_domain):
        domain = make_domain()
        write_user(domain)
        snapshot_user(domain, 5)

        result = _invoke(domain, "--dry-run")

        assert result.exit_code == 0, result.output
        assert output(result) == (
            f"Events to delete: {User.meta_.stream_category}: 6 Total: 6"
        )
        assert stream_positions(domain, user_stream()) == list(range(10))

    def test_nothing_to_delete_asks_nothing(self, make_domain):
        domain = make_domain()
        write_user(domain)

        result = _invoke(domain)

        assert result.exit_code == 0, result.output
        assert output(result) == "Events to delete: Total: 0"


@pytest.mark.no_test_domain
class TestScope:
    def test_category_prunes_only_that_category(self, make_domain):
        domain = make_domain()
        write_user(domain)
        snapshot_user(domain, 5)
        write_account(domain, notes=4)
        category = Account.meta_.stream_category
        domain.event_store._require_adapter().write_message(
            f"{category}:snapshot-1", "SNAPSHOT", {"id": "1", "_version": 2}
        )

        result = _invoke(domain, "--category", category, "--yes")

        assert result.exit_code == 0, result.output
        assert f"Deleted events: {category}: 3 Total: 3" in output(result)
        assert stream_positions(domain, user_stream()) == list(range(10))
        assert stream_positions(domain, account_stream()) == [3]

    def test_a_category_with_no_snapshot_keeps_its_events(self, make_domain):
        domain = make_domain()
        write_user(domain)
        snapshot_user(domain, 5)
        write_account(domain, notes=4)

        result = _invoke(domain, "--category", Account.meta_.stream_category, "--yes")

        assert result.exit_code == 0, result.output
        assert output(result) == "Events to delete: Total: 0"
        assert stream_positions(domain, user_stream()) == list(range(10))

    def test_stream_prunes_a_stream_without_a_snapshot(self, make_domain):
        domain = make_domain()
        write_user(domain)
        snapshot_user(domain, 5)
        write_account(domain, notes=4)

        result = _invoke(domain, "--stream", account_stream(), "--yes")

        assert result.exit_code == 0, result.output
        assert stream_positions(domain, account_stream()) == [3]
        assert stream_positions(domain, user_stream()) == list(range(10))

    @pytest.mark.parametrize(
        "stream",
        [
            "position-app.Listener-prune_cli::user",
            "recovery-checkpoint-app.Listener-prune_cli::user",
            "failed-app.Listener-prune_cli::user",
        ],
    )
    def test_stream_refuses_a_subscription_stream(self, make_domain, stream):
        domain = make_domain()
        for _ in range(3):
            domain.event_store._require_adapter().write_message(
                stream, "Read", {"position": 1}
            )

        result = _invoke(domain, "--stream", stream, "--yes")

        assert result.exit_code == 2
        assert f"--stream '{stream}' names a subscription's position" in output(result)
        assert stream_positions(domain, stream) == [0, 1, 2]


@pytest.mark.no_test_domain
class TestSubscriptions:
    def test_a_subscription_with_no_stored_position_blocks_its_category(
        self, make_domain
    ):
        domain = make_domain(Listener)
        write_user(domain)
        snapshot_user(domain, 5)

        result = _invoke(domain, "--yes")

        assert result.exit_code == 0, result.output
        assert output(result) == "Events to delete: Total: 0"
        assert stream_positions(domain, user_stream()) == list(range(10))

    def test_events_past_the_stored_position_stay(self, make_domain):
        domain = make_domain(Listener)
        write_user(domain)
        snapshot_user(domain, 5)
        store_position(domain, Listener, global_position(domain, user_stream(), 3))

        result = _invoke(domain, "--yes")

        assert result.exit_code == 0, result.output
        assert stream_positions(domain, user_stream()) == [4, 5, 6, 7, 8, 9]

    def test_an_exhausted_event_stays_and_the_dead_letter_queue_still_reads_it(
        self, make_domain
    ):
        domain = make_domain(FailingListener)
        write_user(domain)
        snapshot_user(domain, 5)
        exhausted = exhaust(domain, FailingListener, 2)
        store_position(domain, FailingListener, READ_ALL)
        failed_stream = failed_positions_stream(
            fqn(FailingListener), User.meta_.stream_category
        )
        assert list(exhausted_records(domain.event_store, failed_stream)) == [exhausted]

        result = _invoke(domain, "--yes")

        assert result.exit_code == 0, result.output
        assert stream_positions(domain, user_stream()) == [2, 6, 7, 8, 9]
        assert list(exhausted_records(domain.event_store, failed_stream)) == [exhausted]
        assert global_position(domain, user_stream(), 2) == exhausted

    def test_a_failed_read_deletes_nothing(self, make_domain, monkeypatch):
        domain = make_domain(Listener)
        write_user(domain)
        snapshot_user(domain, 5)
        store_position(domain, Listener, READ_ALL)

        def unreadable(event_store: Any, stream: str) -> Any:
            raise RuntimeError(f"cannot read {stream}")

        monkeypatch.setattr(eventstore_cli, "exhausted_records", unreadable)

        result = _invoke(domain, "--yes")

        assert result.exit_code == 1
        assert "cannot read" in output(result)
        assert "Events to delete" not in result.output
        assert stream_positions(domain, user_stream()) == list(range(10))
