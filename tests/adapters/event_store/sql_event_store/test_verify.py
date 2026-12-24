"""``verify()`` on the SQL event store, which keeps snapshots out of ``$all``."""

from sqlalchemy import update

from protean.infra.integrity import ViolationKind, verify


def seed(store):
    store.write_message("user-1", "Registered", {"n": 1})
    store.write_message("user-1", "Renamed", {"n": 2})


def test_a_valid_snapshot_passes(store):
    seed(store)
    store.write_message("user:snapshot-1", "SNAPSHOT", {"_version": 1})

    report = verify(store)

    assert report.ok is True
    assert report.message_count == 2
    assert report.stream_count == 1


def test_repeated_snapshot_writes_are_not_counted(store):
    seed(store)
    store.write_message("user:snapshot-1", "SNAPSHOT", {"_version": 0})
    store.write_message("user:snapshot-1", "SNAPSHOT", {"_version": 1})

    report = verify(store)

    assert report.ok is True
    assert report.message_count == 2
    assert report.stream_count == 1


def test_a_malformed_snapshot_is_caught(store):
    seed(store)
    store.write_message("user:snapshot-1", "SNAPSHOT", {"state": "no version"})

    report = verify(store)

    assert [(v.kind, v.stream) for v in report.violations] == [
        (ViolationKind.MALFORMED_SNAPSHOT, "user:snapshot-1")
    ]


def test_a_snapshot_ahead_of_its_stream_is_caught(store):
    seed(store)
    store.write_message("user:snapshot-1", "SNAPSHOT", {"_version": 5})

    report = verify(store)

    assert [(v.kind, v.stream) for v in report.violations] == [
        (ViolationKind.SNAPSHOT_AHEAD_OF_STREAM, "user:snapshot-1")
    ]
    assert "head position 1" in report.violations[0].detail


def test_a_snapshot_whose_stream_has_no_events_is_ahead(store):
    store.write_message("user:snapshot-orphan", "SNAPSHOT", {"_version": 0})

    report = verify(store)

    assert [(v.kind, v.stream) for v in report.violations] == [
        (ViolationKind.SNAPSHOT_AHEAD_OF_STREAM, "user:snapshot-orphan")
    ]
    assert report.message_count == 0
    assert report.stream_count == 0


def test_a_malformed_snapshot_whose_stream_has_no_events_is_caught(store):
    store.write_message("user:snapshot-orphan", "SNAPSHOT", {"state": "no version"})

    report = verify(store)

    assert [(v.kind, v.stream) for v in report.violations] == [
        (ViolationKind.MALFORMED_SNAPSHOT, "user:snapshot-orphan")
    ]


def test_a_snapshot_whose_name_gives_no_aggregate_stream_is_malformed(store):
    store.write_message("shop::snapshot-1", "SNAPSHOT", {"_version": 0})

    report = verify(store)

    assert [(v.kind, v.stream) for v in report.violations] == [
        (ViolationKind.MALFORMED_SNAPSHOT, "shop::snapshot-1")
    ]
    assert "does not identify an aggregate stream" in report.violations[0].detail
    assert report.message_count == 0
    assert report.stream_count == 0


def test_an_orphan_snapshot_is_caught_beside_a_valid_one(store):
    seed(store)
    store.write_message("user:snapshot-1", "SNAPSHOT", {"_version": 1})
    store.write_message("user:snapshot-2", "SNAPSHOT", {"_version": 3})

    report = verify(store)

    assert [(v.kind, v.stream) for v in report.violations] == [
        (ViolationKind.SNAPSHOT_AHEAD_OF_STREAM, "user:snapshot-2")
    ]


def test_a_snapshots_row_without_the_marker_is_not_listed(store):
    store.write_message("user:snapshot-1", "SNAPSHOT", {"_version": 0})
    store.write_message("user:snapshot-2", "SNAPSHOT", {"_version": 0})
    snapshots = store._snapshots
    with store._write_engine.begin() as conn:
        conn.execute(
            update(snapshots)
            .where(snapshots.c.stream_name == "user:snapshot-1")
            .values(stream_name="nomarker")
        )

    assert store.snapshot_streams() == ["user:snapshot-2"]
