"""Which messages ``prune_events`` and ``trim_streams`` delete from the SQL event store.

Also covers the loads after a prune.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event

from protean import Aggregate, Domain, Event
from protean.adapters.event_store.sql import prune as prune_module
from protean.adapters.event_store.sql.prune import prune_events, trim_streams
from protean.adapters.event_store.sql.store import SqlEventStore, _Append
from protean.core.aggregate import apply
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import ObjectNotFoundError
from protean.fields import Identifier, String
from tests.shared import FrozenClock

# Past every global position the tests write.
READ_ALL = 1_000_000


def write_events(store: SqlEventStore, stream: str, count: int) -> list[int]:
    """Write ``count`` events to ``stream`` and return their global positions."""
    for index in range(count):
        store.write_message(stream, "Happened", {"n": index})
    return global_positions(store, stream)


def global_positions(store: SqlEventStore, stream: str) -> list[int]:
    return [row["global_position"] for row in store.get_stream_messages(stream)]


def stream_positions(store: SqlEventStore, stream: str) -> list[int]:
    return [row["position"] for row in store.get_stream_messages(stream)]


def snapshot(store: SqlEventStore, stream: str, version: int) -> None:
    category, _, identifier = stream.partition("-")
    store.write_message(
        f"{category}:snapshot-{identifier}", "SNAPSHOT", {"_version": version}
    )


def prune(
    store: SqlEventStore,
    read_positions: dict[str, int] | None = None,
    failed_positions: frozenset[int] = frozenset(),
    category: str | None = None,
    stream: str | None = None,
    dry_run: bool = False,
) -> dict[str, int]:
    return prune_events(
        store,
        read_positions={"user": READ_ALL} if read_positions is None else read_positions,
        failed_positions=failed_positions,
        category=category,
        stream=stream,
        dry_run=dry_run,
    )


class TestSnapshotCoverage:
    def test_events_at_or_below_the_snapshot_version_are_deleted(self, store):
        write_events(store, "user-1", 10)
        snapshot(store, "user-1", 5)

        assert prune(store) == {"user": 6}

        assert stream_positions(store, "user-1") == [6, 7, 8, 9]

    def test_a_stream_without_a_snapshot_keeps_every_event(self, store):
        write_events(store, "user-1", 10)
        snapshot(store, "user-1", 5)
        write_events(store, "user-2", 4)

        prune(store)

        assert stream_positions(store, "user-2") == [0, 1, 2, 3]

    def test_a_snapshot_without_an_integer_version_covers_nothing(self, store):
        write_events(store, "user-1", 4)
        write_events(store, "user-2", 4)
        store.write_message("user:snapshot-1", "SNAPSHOT", {"name": "x"})
        store.write_message("user:snapshot-2", "SNAPSHOT", {"_version": "2"})

        assert prune(store) == {}

        assert stream_positions(store, "user-1") == [0, 1, 2, 3]
        assert stream_positions(store, "user-2") == [0, 1, 2, 3]

    def test_a_snapshot_with_a_boolean_version_covers_nothing(self, store):
        write_events(store, "user-1", 4)
        store.write_message("user:snapshot-1", "SNAPSHOT", {"_version": True})

        assert prune(store) == {}

        assert stream_positions(store, "user-1") == [0, 1, 2, 3]

    def test_a_snapshot_ahead_of_its_stream_covers_nothing(self, store):
        write_events(store, "user-1", 10)
        snapshot(store, "user-1", 50)
        write_events(store, "user-2", 4)
        snapshot(store, "user-2", 3)

        assert prune(store) == {"user": 3}

        assert stream_positions(store, "user-1") == list(range(10))
        assert stream_positions(store, "user-2") == [3]

    def test_bookkeeping_streams_stay_whole(self, store):
        write_events(store, "position-handler-user", 5)
        write_events(store, "failed-handler-user", 3)

        assert prune(store, read_positions={}) == {}

        assert stream_positions(store, "position-handler-user") == [0, 1, 2, 3, 4]
        assert stream_positions(store, "failed-handler-user") == [0, 1, 2]


class TestReadPositions:
    def test_events_past_the_stored_position_stay(self, store):
        positions = write_events(store, "user-1", 10)
        snapshot(store, "user-1", 5)

        # Rule 1 alone would delete positions 4 and 5.
        assert prune(store, read_positions={"user": positions[3]}) == {"user": 4}

        assert stream_positions(store, "user-1") == [4, 5, 6, 7, 8, 9]

    def test_the_lowest_of_the_category_and_all_positions_limits(self, store):
        positions = write_events(store, "user-1", 10)
        snapshot(store, "user-1", 5)

        prune(store, read_positions={"user": READ_ALL, "$all": positions[1]})

        assert stream_positions(store, "user-1") == [2, 3, 4, 5, 6, 7, 8, 9]

    def test_an_all_subscription_behind_every_event_blocks_everything(self, store):
        write_events(store, "user-1", 10)
        snapshot(store, "user-1", 5)

        assert prune(store, read_positions={"user": READ_ALL, "$all": 0}) == {}

        assert stream_positions(store, "user-1") == list(range(10))

    def test_no_stored_position_blocks_only_its_category(self, store):
        write_events(store, "user-1", 10)
        snapshot(store, "user-1", 5)
        write_events(store, "order-1", 4)
        snapshot(store, "order-1", 1)

        # ``order`` has no key, so no subscription limits it.
        assert prune(store, read_positions={"user": -1}) == {"order": 2}

        assert stream_positions(store, "user-1") == list(range(10))
        assert stream_positions(store, "order-1") == [2, 3]


class TestFailedPositions:
    def test_an_event_at_a_failed_position_stays(self, store):
        positions = write_events(store, "user-1", 10)
        snapshot(store, "user-1", 5)

        assert prune(store, failed_positions=frozenset({positions[2]})) == {"user": 5}

        assert stream_positions(store, "user-1") == [2, 6, 7, 8, 9]


class TestNewestEvent:
    def test_a_snapshot_of_the_last_event_leaves_that_event(self, store):
        write_events(store, "user-1", 10)
        snapshot(store, "user-1", 9)

        assert prune(store) == {"user": 9}

        assert stream_positions(store, "user-1") == [9]
        assert store.write_message("user-1", "Happened", {}, expected_version=9) == 10


class TestNamedStream:
    def test_a_named_stream_loses_every_event_the_other_rules_allow(self, store):
        positions = write_events(store, "order-1", 6)
        write_events(store, "order-2", 3)

        assert prune(
            store,
            read_positions={"order": positions[4]},
            failed_positions=frozenset({positions[1]}),
            stream="order-1",
        ) == {"order": 4}

        # Rule 4 alone keeps 5, rule 2 alone keeps 5, rule 3 keeps 1.
        assert stream_positions(store, "order-1") == [1, 5]
        assert stream_positions(store, "order-2") == [0, 1, 2]

    def test_a_named_stream_keeps_the_events_a_subscription_has_not_read(self, store):
        positions = write_events(store, "order-1", 6)

        assert prune(
            store, read_positions={"order": positions[2]}, stream="order-1"
        ) == {"order": 3}

        assert stream_positions(store, "order-1") == [3, 4, 5]

    def test_a_named_stream_ignores_the_snapshots_of_other_streams(self, store):
        write_events(store, "user-1", 10)
        snapshot(store, "user-1", 5)
        write_events(store, "order-1", 3)

        assert prune(store, read_positions={}, stream="order-1") == {"order": 2}

        assert stream_positions(store, "user-1") == list(range(10))

    def test_a_named_stream_with_no_events_deletes_nothing(self, store):
        assert prune(store, stream="order-9") == {}


class TestCategoryOption:
    def test_only_the_named_category_is_pruned(self, store):
        write_events(store, "user-1", 4)
        snapshot(store, "user-1", 2)
        write_events(store, "order-1", 4)
        snapshot(store, "order-1", 2)

        assert prune(store, read_positions={}, category="order") == {"order": 3}

        assert stream_positions(store, "user-1") == [0, 1, 2, 3]
        assert stream_positions(store, "order-1") == [3]


class TestDryRun:
    def test_a_dry_run_counts_what_a_real_run_deletes_and_deletes_nothing(self, store):
        write_events(store, "user-1", 10)
        snapshot(store, "user-1", 5)
        write_events(store, "order-1", 4)
        snapshot(store, "order-1", 1)
        read_positions = {"user": READ_ALL, "order": READ_ALL}

        counts = prune(store, read_positions=read_positions, dry_run=True)

        assert counts == {"user": 6, "order": 2}
        assert len(store.get_all_messages()) == 14
        assert prune(store, read_positions=read_positions) == counts
        assert len(store.get_all_messages()) == 6


class TestBatches:
    def test_each_batch_commits_in_its_own_transaction(self, store, monkeypatch):
        monkeypatch.setattr(prune_module, "BATCH_SIZE", 2)
        write_events(store, "user-1", 7)
        snapshot(store, "user-1", 5)
        commits: list[None] = []
        event.listen(store._engine, "commit", lambda conn: commits.append(None))

        assert prune(store) == {"user": 6}

        assert len(commits) == 3
        assert stream_positions(store, "user-1") == [6]


class TestTrimStreams:
    def test_each_stream_keeps_only_its_newest_message(self, store):
        write_events(store, "position-handler-user", 5)
        write_events(store, "recovery-checkpoint-handler-user", 3)

        assert (
            trim_streams(
                store,
                streams=["position-handler-user", "recovery-checkpoint-handler-user"],
                dry_run=False,
            )
            == 6
        )

        assert stream_positions(store, "position-handler-user") == [4]
        assert stream_positions(store, "recovery-checkpoint-handler-user") == [2]

    def test_a_dry_run_counts_what_a_real_run_deletes_and_deletes_nothing(self, store):
        write_events(store, "position-handler-user", 5)

        assert trim_streams(store, streams=["position-handler-user"], dry_run=True) == 4

        assert stream_positions(store, "position-handler-user") == [0, 1, 2, 3, 4]

    def test_a_stream_named_twice_is_counted_once(self, store):
        write_events(store, "position-handler-user", 5)
        streams = ["position-handler-user", "position-handler-user"]

        assert trim_streams(store, streams=streams, dry_run=True) == 4
        assert trim_streams(store, streams=streams, dry_run=False) == 4

    def test_a_stream_with_one_message_or_none_deletes_nothing(self, store):
        write_events(store, "position-handler-user", 1)

        assert (
            trim_streams(
                store,
                streams=["position-handler-user", "position-gone-user"],
                dry_run=False,
            )
            == 0
        )

        assert stream_positions(store, "position-handler-user") == [0]

    def test_a_stream_not_named_stays_whole(self, store):
        write_events(store, "position-handler-user", 3)
        write_events(store, "position-other-user", 3)
        write_events(store, "failed-handler-user", 3)

        trim_streams(store, streams=["position-handler-user"], dry_run=False)

        assert stream_positions(store, "position-other-user") == [0, 1, 2]
        assert stream_positions(store, "failed-handler-user") == [0, 1, 2]

    def test_a_message_written_after_the_count_stays(self, store):
        write_events(store, "position-handler-user", 3)
        assert trim_streams(store, streams=["position-handler-user"], dry_run=True) == 2
        store.write_message("position-handler-user", "Read", {"position": 9})

        assert (
            trim_streams(store, streams=["position-handler-user"], dry_run=False) == 3
        )

        assert stream_positions(store, "position-handler-user") == [3]

    def test_a_message_written_during_the_delete_stays(self, store):
        write_events(store, "position-handler-user", 3)
        written: list[int] = []

        def write_before_the_delete(conn, cursor, statement, *args):
            if statement.lstrip().upper().startswith("DELETE") and not written:
                # The write runs in the trim's own transaction, after any read
                # the trim made and before its delete statement.
                written.append(
                    store._insert(
                        conn,
                        _Append("position-handler-user", "Read", {}, None, None),
                    )
                )

        event.listen(
            store._write_engine, "before_cursor_execute", write_before_the_delete
        )
        try:
            trim_streams(store, streams=["position-handler-user"], dry_run=False)
        finally:
            event.remove(
                store._write_engine, "before_cursor_execute", write_before_the_delete
            )

        assert written == [3]
        assert stream_positions(store, "position-handler-user") == [3]

    def test_a_message_past_the_read_limit_stays(self, store):
        read = write_events(store, "position-handler-user", 5)[2]

        assert (
            trim_streams(
                store,
                streams=["position-handler-user"],
                read_limit=read,
                dry_run=True,
            )
            == 3
        )
        assert (
            trim_streams(
                store,
                streams=["position-handler-user"],
                read_limit=read,
                dry_run=False,
            )
            == 3
        )

        assert stream_positions(store, "position-handler-user") == [3, 4]

    def test_the_newest_message_stays_below_the_read_limit(self, store):
        write_events(store, "position-handler-user", 3)

        trim_streams(
            store,
            streams=["position-handler-user"],
            read_limit=READ_ALL,
            dry_run=False,
        )

        assert stream_positions(store, "position-handler-user") == [2]

    def test_the_next_write_keeps_its_expected_version(self, store):
        write_events(store, "position-handler-user", 5)

        trim_streams(store, streams=["position-handler-user"], dry_run=False)

        assert (
            store.write_message(
                "position-handler-user", "Read", {"position": 9}, expected_version=4
            )
            == 5
        )


# The aggregate the load tests prune.


class Registered(Event, part_of="User"):
    user_id = Identifier(required=True)
    name = String()


class Renamed(Event, part_of="User"):
    user_id = Identifier(required=True)
    name = String()


class User(Aggregate, event_sourced=True):
    name = String()

    @apply
    def on_registered(self, event: Registered) -> None:
        self.id = event.user_id
        self.name = event.name

    @apply
    def on_renamed(self, event: Renamed) -> None:
        self.name = event.name


def register_user(domain: Domain) -> None:
    domain.register(User)
    domain.register(Registered)
    domain.register(Renamed)


@pytest.fixture
def domain(make_shared_domain) -> Domain:
    """Return a domain on a SQL event store, with ``User`` registered."""
    # The tests write their snapshots themselves.
    return make_shared_domain(register_user, snapshot_threshold=1000)


def user_stream(kind: str = "") -> str:
    return f"{User.meta_.stream_category}{kind}-1"


def write_user(domain: Domain, renames: int) -> None:
    """Write user ``1``'s ``Registered`` event and ``renames`` ``Renamed`` events."""
    with UnitOfWork():
        user = User(id="1")
        user.raise_(Registered(user_id="1", name="name-0"))
        for index in range(1, renames + 1):
            user.raise_(Renamed(user_id="1", name=f"name-{index}"))
        domain.repository_for(User).add(user)


def prune_user_stream(domain: Domain, snapshot_version: int) -> None:
    """Snapshot user ``1`` at ``snapshot_version``, then prune what it covers."""
    event_store = domain.event_store
    aggregate = event_store.load_aggregate(User, "1", at_version=snapshot_version)
    store = event_store._require_adapter()
    store.write_message(user_stream(":snapshot"), "SNAPSHOT", aggregate.to_dict())
    prune_events(
        store,
        read_positions={},
        failed_positions=frozenset(),
        category=None,
        stream=None,
        dry_run=False,
    )
    assert stream_positions(store, user_stream())[0] == snapshot_version + 1


@pytest.mark.no_test_domain
class TestLoadsAfterAPrune:
    def test_the_current_load_returns_the_state_before_the_prune(self, domain):
        write_user(domain, renames=9)
        before = domain.event_store.load_aggregate(User, "1")

        prune_user_stream(domain, snapshot_version=5)

        after = domain.event_store.load_aggregate(User, "1")
        assert after.to_dict() == before.to_dict()
        assert (after.name, after._version) == ("name-9", 9)

    def test_a_version_before_the_snapshot_is_not_found(self, domain):
        write_user(domain, renames=9)
        prune_user_stream(domain, snapshot_version=5)

        with pytest.raises(
            ObjectNotFoundError, match="cannot be rebuilt from its events"
        ):
            domain.event_store.load_aggregate(User, "1", at_version=2)

    def test_a_version_at_or_after_the_snapshot_still_loads(self, domain):
        write_user(domain, renames=9)
        prune_user_stream(domain, snapshot_version=5)

        at_snapshot = domain.event_store.load_aggregate(User, "1", at_version=5)
        after = domain.event_store.load_aggregate(User, "1", at_version=7)

        assert (at_snapshot.name, at_snapshot._version) == ("name-5", 5)
        assert (after.name, after._version) == ("name-7", 7)

    def test_a_full_replay_of_a_pruned_stream_is_not_found(self, domain):
        write_user(domain, renames=9)
        prune_user_stream(domain, snapshot_version=5)
        # A snapshot that no longer constructs makes the load replay every event.
        domain.event_store._require_adapter().write_message(
            user_stream(":snapshot"), "SNAPSHOT", {"_version": 5, "obsolete_field": "x"}
        )

        with pytest.raises(
            ObjectNotFoundError, match="cannot be rebuilt from its events"
        ):
            domain.event_store.load_aggregate(User, "1")

    def test_a_replay_past_a_kept_first_event_is_not_found(self, domain):
        write_user(domain, renames=9)
        event_store = domain.event_store
        store = event_store._require_adapter()
        aggregate = event_store.load_aggregate(User, "1", at_version=5)
        store.write_message(user_stream(":snapshot"), "SNAPSHOT", aggregate.to_dict())
        # A Failed record keeps position 0, so the stream still starts at 0.
        prune_events(
            store,
            read_positions={},
            failed_positions=frozenset(global_positions(store, user_stream())[:1]),
            category=None,
            stream=None,
            dry_run=False,
        )
        assert stream_positions(store, user_stream()) == [0, 6, 7, 8, 9]

        with pytest.raises(ObjectNotFoundError, match="no event at position 1"):
            event_store.load_aggregate(User, "1", at_version=3)
        with pytest.raises(ObjectNotFoundError, match="no event at position 1"):
            event_store.create_snapshot(User, "1")
        user = event_store.load_aggregate(User, "1")
        assert (user.name, user._version) == ("name-9", 9)

    def test_a_load_from_a_snapshot_whose_next_events_were_pruned_is_not_found(
        self, domain
    ):
        write_user(domain, renames=9)
        prune_user_stream(domain, snapshot_version=5)
        store = domain.event_store._require_adapter()
        # A named stream loses the events after its snapshot too.
        prune_events(
            store,
            read_positions={},
            failed_positions=frozenset(),
            category=None,
            stream=user_stream(),
            dry_run=False,
        )
        assert stream_positions(store, user_stream()) == [9]

        with pytest.raises(ObjectNotFoundError, match="no event at position 6"):
            domain.event_store.load_aggregate(User, "1")
        with pytest.raises(ObjectNotFoundError, match="no event at position 6"):
            domain.event_store.load_aggregate(User, "1", at_version=9)


@pytest.mark.no_test_domain
class TestSnapshotsAfterAPrune:
    def test_a_snapshot_of_a_pruned_stream_is_not_rebuilt(self, domain):
        write_user(domain, renames=9)
        prune_user_stream(domain, snapshot_version=5)
        store = domain.event_store._require_adapter()

        with pytest.raises(
            ObjectNotFoundError, match="cannot be rebuilt from its events"
        ):
            domain.event_store.create_snapshot(User, "1")

        kept = store.get_last_stream_message(user_stream(":snapshot"))
        assert (kept["data"]["name"], kept["data"]["_version"]) == ("name-5", 5)
        user = domain.event_store.load_aggregate(User, "1")
        assert (user.name, user._version) == ("name-9", 9)

    def test_a_bulk_rebuild_skips_a_pruned_stream(self, domain, caplog):
        write_user(domain, renames=9)
        prune_user_stream(domain, snapshot_version=5)
        with UnitOfWork():
            user = User(id="2")
            user.raise_(Registered(user_id="2", name="other"))
            domain.repository_for(User).add(user)
        store = domain.event_store._require_adapter()

        assert domain.event_store.create_snapshots(User) == 1

        kept = store.get_last_stream_message(user_stream(":snapshot"))
        assert kept["data"]["_version"] == 5
        assert (
            store.get_last_stream_message(f"{User.meta_.stream_category}:snapshot-2")[
                "data"
            ]["name"]
            == "other"
        )
        assert any(
            "cannot be rebuilt from its events" in r.getMessage()
            for r in caplog.records
        )


def rename_user(domain: Domain, first: int, last: int) -> None:
    """Write user ``1``'s ``Renamed`` events ``first`` to ``last``."""
    with UnitOfWork():
        user = domain.repository_for(User).get("1")
        for index in range(first, last + 1):
            user.raise_(Renamed(user_id="1", name=f"name-{index}"))
        domain.repository_for(User).add(user)


def prune_covered(store: SqlEventStore) -> None:
    prune_events(
        store,
        read_positions={},
        failed_positions=frozenset(),
        category=None,
        stream=None,
        dry_run=False,
    )


@pytest.mark.no_test_domain
class TestOlderSnapshotWrites:
    def test_a_delayed_older_snapshot_leaves_the_newer_one(self, domain):
        store = domain.event_store._require_adapter()
        write_user(domain, renames=5)
        domain.create_snapshot(User, "1")
        older = store.get_last_stream_message(user_stream(":snapshot"))["data"]
        rename_user(domain, 6, 9)
        domain.create_snapshot(User, "1")
        prune_covered(store)
        assert stream_positions(store, user_stream()) == [9]

        store.write_message(user_stream(":snapshot"), "SNAPSHOT", older)

        row = store.get_last_stream_message(user_stream(":snapshot"))
        assert (row["data"]["_version"], row["position"]) == (9, 1)
        user = domain.repository_for(User).get("1")
        assert (user.name, user._version) == ("name-9", 9)

    def test_a_load_that_lost_a_race_leaves_the_newer_snapshot(
        self, make_shared_domain, monkeypatch
    ):
        domain = make_shared_domain(register_user, snapshot_threshold=3)
        write_user(domain, renames=2)
        store = domain.event_store._require_adapter()
        write = store.write_message
        load_writes: list[int] = []

        def write_after_another_writer(
            stream_name, message_type, data, *args, **kwargs
        ):
            if ":snapshot-" in stream_name and not load_writes:
                load_writes.append(data["_version"])
                # The other writer runs before the load's snapshot write lands.
                domain.config["snapshot_threshold"] = 1000
                rename_user(domain, 3, 9)
                newer = domain.event_store.load_aggregate(User, "1").to_dict()
                write(stream_name, message_type, newer)
                prune_covered(store)
                assert stream_positions(store, user_stream()) == [9]
            return write(stream_name, message_type, data, *args, **kwargs)

        monkeypatch.setattr(store, "write_message", write_after_another_writer)

        loaded = domain.event_store.load_aggregate(User, "1")

        assert (loaded._version, load_writes) == (2, [2])
        row = store.get_last_stream_message(user_stream(":snapshot"))
        assert (row["data"]["_version"], row["position"]) == (9, 0)
        user = domain.event_store.load_aggregate(User, "1")
        assert (user.name, user._version) == ("name-9", 9)

    def test_an_older_write_in_a_unit_of_work_leaves_the_newer_snapshot(
        self, make_shared_domain
    ):
        domain = make_shared_domain(register_user)
        store = domain.event_store._require_adapter()
        write_user(domain, renames=5)
        domain.create_snapshot(User, "1")
        older = store.get_last_stream_message(user_stream(":snapshot"))["data"]
        rename_user(domain, 6, 9)
        domain.create_snapshot(User, "1")
        prune_covered(store)

        with UnitOfWork():
            store.write_message(user_stream(":snapshot"), "SNAPSHOT", older)

        row = store.get_last_stream_message(user_stream(":snapshot"))
        assert (row["data"]["_version"], row["position"]) == (9, 1)
        user = domain.repository_for(User).get("1")
        assert (user.name, user._version) == ("name-9", 9)

    def test_a_rebuild_replaces_a_snapshot_ahead_of_its_stream(self, domain):
        store = domain.event_store._require_adapter()
        write_user(domain, renames=3)
        store.write_message(user_stream(":snapshot"), "SNAPSHOT", {"_version": 50})

        domain.create_snapshot(User, "1")

        row = store.get_last_stream_message(user_stream(":snapshot"))
        assert (row["data"]["_version"], row["data"]["name"]) == (3, "name-3")
        user = domain.repository_for(User).get("1")
        assert (user.name, user._version) == ("name-3", 3)


@pytest.mark.no_test_domain
class TestAsOfLoadsAfterAPrune:
    @pytest.fixture
    def clock(self, domain: Domain) -> FrozenClock:
        clock = FrozenClock(datetime.now(UTC))
        domain.clock = clock
        return clock

    def write_user_hourly(self, domain: Domain, clock: FrozenClock) -> None:
        """Write user ``1``'s ten events, one hour apart."""
        with UnitOfWork():
            user = User(id="1")
            user.raise_(Registered(user_id="1", name="name-0"))
            domain.repository_for(User).add(user)
        for index in range(1, 10):
            clock.advance(timedelta(hours=1))
            with UnitOfWork():
                user = domain.repository_for(User).get("1")
                user.raise_(Renamed(user_id="1", name=f"name-{index}"))
                domain.repository_for(User).add(user)

    def test_a_time_before_the_snapshot_is_not_found(self, domain, clock):
        start = clock.now()
        self.write_user_hourly(domain, clock)
        prune_user_stream(domain, snapshot_version=5)

        with pytest.raises(
            ObjectNotFoundError, match="cannot be rebuilt from its events"
        ):
            domain.event_store.load_aggregate(
                User, "1", as_of=start + timedelta(hours=2, minutes=30)
            )

    def test_a_time_before_every_kept_event_is_not_found(self, domain, clock):
        start = clock.now()
        self.write_user_hourly(domain, clock)
        prune_user_stream(domain, snapshot_version=5)

        with pytest.raises(
            ObjectNotFoundError, match="cannot be rebuilt from its events"
        ):
            domain.event_store.load_aggregate(
                User, "1", as_of=start + timedelta(hours=5, minutes=30)
            )

    def test_a_time_before_an_event_pruned_after_a_kept_one_is_not_found(
        self, domain, clock
    ):
        start = clock.now()
        self.write_user_hourly(domain, clock)
        event_store = domain.event_store
        store = event_store._require_adapter()
        aggregate = event_store.load_aggregate(User, "1", at_version=5)
        store.write_message(user_stream(":snapshot"), "SNAPSHOT", aggregate.to_dict())
        # A Failed record keeps position 0, so the stream still starts at 0.
        prune_events(
            store,
            read_positions={},
            failed_positions=frozenset(global_positions(store, user_stream())[:1]),
            category=None,
            stream=None,
            dry_run=False,
        )
        assert stream_positions(store, user_stream()) == [0, 6, 7, 8, 9]

        with pytest.raises(ObjectNotFoundError, match="no event at position 1"):
            event_store.load_aggregate(
                User, "1", as_of=start + timedelta(hours=2, minutes=30)
            )
        user = event_store.load_aggregate(
            User, "1", as_of=start + timedelta(hours=7, minutes=30)
        )
        assert (user.name, user._version) == ("name-7", 7)

    def test_a_time_after_the_snapshot_loads_from_it(self, domain, clock):
        start = clock.now()
        self.write_user_hourly(domain, clock)
        prune_user_stream(domain, snapshot_version=5)

        user = domain.event_store.load_aggregate(
            User, "1", as_of=start + timedelta(hours=7, minutes=30)
        )

        assert (user.name, user._version) == ("name-7", 7)

    def test_a_time_before_a_kept_event_stamped_later_is_not_found(self, domain, clock):
        start = clock.now()
        # Position 6 is stamped at hour 10, after position 7 at hour 7.
        hours = [0, 1, 2, 3, 4, 5, 10, 7, 8, 9]
        with UnitOfWork():
            user = User(id="1")
            user.raise_(Registered(user_id="1", name="name-0"))
            domain.repository_for(User).add(user)
        for index in range(1, 10):
            clock.advance(timedelta(hours=hours[index] - hours[index - 1]))
            with UnitOfWork():
                user = domain.repository_for(User).get("1")
                user.raise_(Renamed(user_id="1", name=f"name-{index}"))
                domain.repository_for(User).add(user)
        prune_user_stream(domain, snapshot_version=5)

        with pytest.raises(
            ObjectNotFoundError, match="event written after .* before position 7"
        ):
            domain.event_store.load_aggregate(
                User, "1", as_of=start + timedelta(hours=7, minutes=30)
            )
