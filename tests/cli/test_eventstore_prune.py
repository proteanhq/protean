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
from protean.core.process_manager import BaseProcessManager
from protean.core.unit_of_work import UnitOfWork
from protean.fields import Identifier, String
from protean.server import Engine
from protean.server.subscription.event_store_subscription import (
    EventStoreSubscription,
    reconstruct_unresolved,
)
from protean.server.subscription_status import (
    SubscriptionStatus,
    collect_subscription_statuses,
)
from protean.utils import fqn
from protean.utils.dlq import (
    exhausted_records,
    failed_positions_stream,
    recovery_checkpoint_stream,
)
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

_built_domains: list[Domain] = []


def _new_domain(*args, **kwargs) -> Domain:
    """Return a new domain that ``_close_built_domains`` closes after the test."""
    domain = Domain(*args, **kwargs)
    _built_domains.append(domain)
    return domain


@pytest.fixture(autouse=True)
def _close_built_domains():
    """Close each domain a test left open, so the next test can register its classes."""
    yield
    while _built_domains:
        domain = _built_domains.pop()
        if not domain._closed:
            domain.close()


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


class OtherListener(BaseEventHandler):
    @handle(Registered)
    def on_registered(self, event: Registered) -> None:
        pass


class AllListener(BaseEventHandler):
    @handle("$any")
    def on_any(self, event: BaseEvent) -> None:
        pass


class FailingListener(BaseEventHandler):
    @handle(Renamed)
    def on_renamed(self, event: Renamed) -> None:
        raise RuntimeError("boom")


# ``FlakyListener`` fails while this holds True.
FLAKY = {"fail": True}


class FlakyListener(BaseEventHandler):
    @handle(Renamed)
    def on_renamed(self, event: Renamed) -> None:
        if FLAKY["fail"]:
            raise RuntimeError("boom")


class Onboarding(BaseProcessManager):
    user_id = Identifier()

    @handle(Registered, start=True, correlate="user_id")
    def on_registered(self, event: Registered) -> None:
        self.user_id = event.user_id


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

    Each element passed in is registered on ``User``, or with the options of
    an ``(element, options)`` pair. The domain's context stays active until
    the test ends.
    """
    made: list[tuple[Domain, Any]] = []

    def make(*elements: type | tuple[type, dict[str, Any]]) -> Domain:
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
        domain = _new_domain(root_path=str(tmp_path), name="PruneCli")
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
        for element in elements:
            if isinstance(element, tuple):
                domain.register(element[0], **element[1])
            else:
                domain.register(element, part_of=User)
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
    stream_category: str | None = None,
) -> None:
    """Run ``action`` on ``handler_cls``'s subscription to ``stream_category``.

    ``stream_category`` defaults to ``User``'s category.
    """
    engine = Engine(domain=domain, test_mode=False)
    subscription = EventStoreSubscription(
        engine,
        stream_category or User.meta_.stream_category,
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
    domain: Domain,
    handler_cls: type[BaseEventHandler],
    position: int,
    stream_category: str | None = None,
) -> None:
    async def write(subscription: EventStoreSubscription) -> None:
        await subscription.write_position(position)

    run_subscription(domain, handler_cls, write, stream_category)


def fail_once(
    domain: Domain, handler_cls: type[BaseEventHandler], position: int
) -> int:
    """Fail ``handler_cls`` once on user ``1``'s event at ``position``.

    Returns the event's global position, which stays Failed.
    """
    message = domain.event_store.read(user_stream(), position=position, limit=1)[0]

    async def drive(subscription: EventStoreSubscription) -> None:
        await subscription.process_batch([message])

    run_subscription(domain, handler_cls, drive)
    return global_position(domain, user_stream(), position)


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
    domain = _new_domain(root_path=str(tmp_path), name="PruneCli")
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
            "Once these events are deleted, a load that needs one of them raises "
            "ObjectNotFoundError, such as an at_version or as_of before the "
            "stream's snapshot. "
            "A $all subscription that reads from before these events waits "
            "gap_timeout_seconds at each deleted position. "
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
        assert stream_positions(domain, account_stream()) == [0, 1, 2, 3]

    def test_stream_prunes_a_stream_without_a_snapshot(self, make_domain):
        domain = make_domain()
        write_user(domain)
        snapshot_user(domain, 5)
        write_account(domain, notes=4)

        result = _invoke(domain, "--stream", account_stream(), "--yes")

        assert result.exit_code == 0, result.output
        assert (
            "A load of the stream's current state also raises when it would "
            "replay a deleted event." in output(result)
        )
        assert stream_positions(domain, account_stream()) == [3]
        assert stream_positions(domain, user_stream()) == list(range(10))

    def test_a_category_with_a_dash_exits_2(self, make_domain):
        domain = make_domain()
        write_user(domain)
        snapshot_user(domain, 5)

        result = _invoke(domain, "--category", user_stream(), "--yes")

        assert result.exit_code == 2
        assert f"--category '{user_stream()}' holds a '-'" in output(result)
        assert stream_positions(domain, user_stream()) == list(range(10))

    def test_a_stream_outside_the_category_exits_2(self, make_domain):
        domain = make_domain()
        write_user(domain)
        snapshot_user(domain, 5)
        category = Account.meta_.stream_category

        result = _invoke(
            domain, "--stream", user_stream(), "--category", category, "--yes"
        )

        assert result.exit_code == 2
        assert (
            f"--stream '{user_stream()}' is not in --category '{category}'"
            in output(result)
        )
        assert stream_positions(domain, user_stream()) == list(range(10))

    def test_stream_refuses_a_process_manager_stream(self, make_domain):
        domain = make_domain(
            (Onboarding, {"stream_categories": [User.meta_.stream_category]})
        )
        stream = f"{Onboarding.meta_.stream_category}-1"
        for _ in range(3):
            domain.event_store._require_adapter().write_message(
                stream, "Transition", {"user_id": "1"}
            )

        result = _invoke(domain, "--stream", stream, "--yes")

        assert result.exit_code == 2
        assert f"--stream '{stream}' names a process manager's stream" in output(result)
        assert stream_positions(domain, stream) == [0, 1, 2]

    def test_stream_prunes_an_aggregate_stream_next_to_a_process_manager(
        self, make_domain
    ):
        domain = make_domain(
            (Onboarding, {"stream_categories": [User.meta_.stream_category]})
        )
        write_account(domain, notes=4)

        result = _invoke(domain, "--stream", account_stream(), "--yes")

        assert result.exit_code == 0, result.output
        assert stream_positions(domain, account_stream()) == [3]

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

    def test_a_failed_event_stays(self, make_domain):
        domain = make_domain(FailingListener)
        write_user(domain)
        snapshot_user(domain, 5)
        failed = fail_once(domain, FailingListener, 2)
        store_position(domain, FailingListener, READ_ALL)
        subscriber = fqn(FailingListener)
        unresolved, _, _ = reconstruct_unresolved(
            domain.event_store,
            recovery_checkpoint_stream(subscriber, User.meta_.stream_category),
            failed_positions_stream(subscriber, User.meta_.stream_category),
        )
        assert list(unresolved) == [failed]
        assert (
            list(
                exhausted_records(
                    domain.event_store,
                    failed_positions_stream(subscriber, User.meta_.stream_category),
                )
            )
            == []
        )

        result = _invoke(domain, "--yes")

        assert result.exit_code == 0, result.output
        assert stream_positions(domain, user_stream()) == [2, 6, 7, 8, 9]

    def test_dlq_replay_finds_a_kept_exhausted_event(self, make_domain, monkeypatch):
        monkeypatch.setitem(FLAKY, "fail", True)
        domain = make_domain(FlakyListener)
        write_user(domain)
        snapshot_user(domain, 5)
        exhausted = exhaust(domain, FlakyListener, 2)
        store_position(domain, FlakyListener, READ_ALL)
        assert _invoke(domain, "--yes").exit_code == 0
        assert stream_positions(domain, user_stream()) == [2, 6, 7, 8, 9]
        monkeypatch.setitem(FLAKY, "fail", False)

        with patch("protean.cli.eventstore.load_domain", return_value=domain):
            result = runner.invoke(
                app,
                ["eventstore", "dlq", "replay", str(exhausted), "--yes"],
                env=WIDE,
            )

        assert result.exit_code == 0, result.output
        failed_stream = failed_positions_stream(
            fqn(FlakyListener), User.meta_.stream_category
        )
        assert list(exhausted_records(domain.event_store, failed_stream)) == []

    def test_an_unknown_status_blocks_its_category(self, make_domain, monkeypatch):
        domain = make_domain(Listener)
        write_user(domain)
        snapshot_user(domain, 5)
        store_position(domain, Listener, READ_ALL)
        event_store = domain.event_store
        read_last = event_store._get_last_stream_message

        def unreadable_position(stream_name: str, *args: Any, **kwargs: Any) -> Any:
            if stream_name.startswith("position-"):
                raise RuntimeError(f"cannot read {stream_name}")
            return read_last(stream_name, *args, **kwargs)

        monkeypatch.setattr(
            event_store, "_get_last_stream_message", unreadable_position
        )
        statuses = collect_subscription_statuses(domain)
        assert [status.status for status in statuses] == ["unknown"]

        result = _invoke(domain, "--yes")

        assert result.exit_code == 0, result.output
        assert output(result) == "Events to delete: Total: 0"
        assert stream_positions(domain, user_stream()) == list(range(10))

    def test_a_stream_subscription_does_not_count(self, make_domain):
        domain = make_domain(
            (Listener, {"part_of": User, "subscription_type": "stream"})
        )
        write_user(domain)
        snapshot_user(domain, 5)
        statuses = collect_subscription_statuses(domain)
        assert [status.subscription_type for status in statuses] == ["stream"]

        result = _invoke(domain, "--yes")

        assert result.exit_code == 0, result.output
        assert stream_positions(domain, user_stream()) == [6, 7, 8, 9]

    def test_a_position_stream_with_no_registered_subscription_does_not_count(
        self, make_domain
    ):
        domain = make_domain()
        write_user(domain)
        snapshot_user(domain, 5)
        domain.event_store._require_adapter().write_message(
            f"position-tests.Gone-{User.meta_.stream_category}", "Read", {"position": 0}
        )

        result = _invoke(domain, "--yes")

        assert result.exit_code == 0, result.output
        assert stream_positions(domain, user_stream()) == [6, 7, 8, 9]

    def test_the_lowest_position_of_two_subscriptions_limits(self, make_domain):
        domain = make_domain(Listener, OtherListener)
        write_user(domain)
        snapshot_user(domain, 5)
        store_position(domain, Listener, global_position(domain, user_stream(), 3))
        store_position(domain, OtherListener, global_position(domain, user_stream(), 1))

        result = _invoke(domain, "--yes")

        assert result.exit_code == 0, result.output
        assert stream_positions(domain, user_stream()) == list(range(2, 10))

    def test_an_all_subscription_limits_every_category(self, make_domain):
        domain = make_domain((AllListener, {"stream_category": "$all"}))
        write_user(domain)
        snapshot_user(domain, 5)
        store_position(
            domain,
            AllListener,
            global_position(domain, user_stream(), 3),
            stream_category="$all",
        )

        result = _invoke(domain, "--yes")

        assert result.exit_code == 0, result.output
        assert stream_positions(domain, user_stream()) == [4, 5, 6, 7, 8, 9]

    def test_the_next_save_after_a_prune_of_the_last_event_succeeds(self, make_domain):
        domain = make_domain()
        write_user(domain)
        snapshot_user(domain, 9)
        assert _invoke(domain, "--yes").exit_code == 0
        assert stream_positions(domain, user_stream()) == [9]

        with UnitOfWork():
            repository = domain.repository_for(User)
            user = repository.get("1")
            user.raise_(Renamed(user_id="1", name="after"))
            repository.add(user)

        assert stream_positions(domain, user_stream()) == [9, 10]
        assert domain.repository_for(User).get("1").name == "after"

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


def status(stream_category: str, current_position: str | None) -> SubscriptionStatus:
    return SubscriptionStatus(
        name=f"handler-{stream_category}",
        handler_name="Handler",
        subscription_type="event_store",
        stream_category=stream_category,
        lag=None,
        pending=0,
        current_position=current_position,
        head_position=None,
        status="ok",
        consumer_count=0,
        dlq_depth=0,
    )


class TestReadPositions:
    def test_a_stream_subscription_counts_for_its_category(self):
        assert eventstore_cli._read_positions([status("user-1", "7")]) == {"user": 7}

    def test_an_unreadable_position_blocks_its_category(self):
        assert eventstore_cli._read_positions([status("user", "abc")]) == {"user": -1}

    def test_the_lowest_position_per_category_counts(self):
        statuses = [status("user", "7"), status("user", "3"), status("$all", "9")]

        assert eventstore_cli._read_positions(statuses) == {"user": 3, "$all": 9}
