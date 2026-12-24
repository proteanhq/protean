"""``verify()`` reads a real Message DB store.

The tests in ``tests/event_store/test_verify.py`` run every violation branch
over a Python list that stands in for a store. These tests check ``$all`` paging
on Message DB. They also check that the adapter returns the raw-dict keys
``verify`` reads: ``id``, ``position``, ``global_position``, ``stream_name`` and
``data``. The one violation asserted here is a NULL or non-object ``data``
column. Message DB accepts such a value. The Message DB client passes the row to
``verify`` instead of raising.
"""

import pytest

from protean.adapters.event_store.message_db import _superuser_connection
from protean.infra.integrity import ViolationKind


@pytest.mark.message_db
class TestMessageDBVerify:
    @pytest.fixture(autouse=True)
    def initialize_domain(self, test_domain):
        test_domain.init(traverse=False)

    def test_empty_store_passes(self, test_domain):
        report = test_domain.event_store.verify()

        assert report.ok is True
        assert report.message_count == 0

    def test_clean_store_with_events_and_snapshot_passes(self, test_domain):
        store = test_domain.event_store._adapter
        metadata = {
            "domain": {"kind": "EVENT"},
            "headers": {"type": "Registered", "stream": "test::user-abc"},
        }
        store.write_message("test::user-abc", "Registered", {"n": 1}, metadata)
        store.write_message("test::user-abc", "Renamed", {"n": 2}, metadata)
        store.write_message("test::user:snapshot-abc", "SNAPSHOT", {"_version": 1})

        report = test_domain.event_store.verify()

        assert report.ok is True
        assert report.violations == ()
        assert report.message_count == 2
        assert report.stream_count == 1

    def test_events_of_an_aggregate_named_snapshot_are_counted(self, test_domain):
        store = test_domain.event_store._adapter
        stream = "test::snapshot-abc"
        metadata = {
            "domain": {"kind": "EVENT"},
            "headers": {"type": "Taken", "stream": stream},
        }
        store.write_message(stream, "Taken", {"n": 1}, metadata)
        store.write_message(stream, "Taken", {"n": 2}, metadata)

        report = test_domain.event_store.verify()

        assert report.violations == ()
        assert report.message_count == 2
        assert report.stream_count == 1

    def test_repeated_snapshot_writes_are_not_counted(self, test_domain):
        store = test_domain.event_store._adapter
        metadata = {
            "domain": {"kind": "EVENT"},
            "headers": {"type": "Registered", "stream": "test::user-abc"},
        }
        store.write_message("test::user-abc", "Registered", {"n": 1}, metadata)
        store.write_message("test::user-abc", "Renamed", {"n": 2}, metadata)
        store.write_message("test::user:snapshot-abc", "SNAPSHOT", {"_version": 0})
        store.write_message("test::user:snapshot-abc", "SNAPSHOT", {"_version": 1})

        report = test_domain.event_store.verify()

        assert report.ok is True
        assert report.message_count == 2
        assert report.stream_count == 1

    @pytest.mark.parametrize(
        "body, detail",
        [
            (None, "Message data is NULL."),
            ("[]", "Message data is a list, not an object."),
        ],
        ids=["null", "array"],
    )
    def test_message_with_null_or_non_object_data_is_reported(
        self, test_domain, body, detail
    ):
        store = test_domain.event_store._adapter
        metadata = {
            "domain": {"kind": "EVENT"},
            "headers": {"type": "Registered", "stream": "test::user-abc"},
        }
        for n in range(3):
            store.write_message("test::user-abc", "Registered", {"n": n}, metadata)

        # The ``message_store`` role cannot UPDATE, so connect as ``postgres``.
        conn = _superuser_connection(test_domain.config["event_store"]["database_uri"])
        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    "UPDATE message_store.messages SET data = %s::jsonb "
                    "WHERE stream_name = %s AND position = 1",
                    (body, "test::user-abc"),
                )
            conn.commit()
        finally:
            conn.close()

        report = test_domain.event_store.verify()

        assert report.ok is False
        assert len(report.violations) == 1
        violation = report.violations[0]
        assert violation.kind == ViolationKind.MALFORMED_MESSAGE
        assert violation.stream == "test::user-abc"
        assert violation.position == 1
        assert violation.detail == detail

    def test_snapshot_whose_stream_has_no_events_is_ahead(self, test_domain):
        store = test_domain.event_store._adapter
        store.write_message("test::user:snapshot-orphan", "SNAPSHOT", {"_version": 0})

        report = test_domain.event_store.verify()

        assert [(v.kind, v.stream) for v in report.violations] == [
            (ViolationKind.SNAPSHOT_AHEAD_OF_STREAM, "test::user:snapshot-orphan")
        ]
        assert report.message_count == 0
        assert report.stream_count == 0

    def test_malformed_snapshot_whose_stream_has_no_events_is_caught(self, test_domain):
        store = test_domain.event_store._adapter
        store.write_message(
            "test::user:snapshot-orphan", "SNAPSHOT", {"state": "no version"}
        )

        report = test_domain.event_store.verify()

        assert [(v.kind, v.stream) for v in report.violations] == [
            (ViolationKind.MALFORMED_SNAPSHOT, "test::user:snapshot-orphan")
        ]
