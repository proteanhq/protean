import datetime
import logging
from enum import Enum
from unittest.mock import patch
from uuid import uuid4

import pytest
from pydantic import field_validator

from protean import Aggregate, Event, ValueObject, invariant
from protean._deprecation import RemovedInProtean021Warning
from protean.core.aggregate import apply
from protean.core.unit_of_work import UnitOfWork
from protean.core.value_object import value_object_from_entity
from protean.exceptions import ValidationError
from protean.fields import Identifier, String, field, timestamp
from protean.fields import ValueObject as ValueObjectField


class UserStatus(Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"


class UserRegistered(Event, part_of="User"):
    user_id: Identifier(required=True)
    name: String(max_length=50, required=True)
    email: String(required=True)


class UserActivated(Event, part_of="User"):
    user_id: Identifier(required=True)


class UserRenamed(Event, part_of="User"):
    user_id: Identifier(required=True)
    name: String(required=True, max_length=50)


class User(Aggregate, event_sourced=True):
    user_id: Identifier(identifier=True)
    name: String(max_length=50, required=True)
    email: String(required=True)
    status: String(choices=UserStatus)
    retries: int = 3

    @invariant.post
    def name_is_not_reserved(self):
        if self.name == "RESERVED":
            raise ValidationError({"name": ["is reserved"]})

    @classmethod
    def register(cls, user_id, name, email):
        user = cls(user_id=user_id, name=name, email=email)
        user.raise_(UserRegistered(user_id=user_id, name=name, email=email))
        return user

    def activate(self):
        self.raise_(UserActivated(user_id=self.user_id))

    def change_name(self, name):
        self.raise_(UserRenamed(user_id=self.user_id, name=name))

    @apply
    def registered(self, event: UserRegistered):
        self.user_id = event.user_id
        self.name = event.name
        self.email = event.email
        self.status = UserStatus.INACTIVE.value
        self.retries = 3

    @apply
    def activated(self, event: UserActivated):
        self.status = UserStatus.ACTIVE.value

    @apply
    def renamed(self, event: UserRenamed):
        self.name = event.name


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(UserRegistered)
    test_domain.register(UserActivated)
    test_domain.register(UserRenamed)
    test_domain.init(traverse=False)


def _snapshot_stream(identifier):
    return f"test::user:snapshot-{identifier}"


def _aggregate_stream(identifier):
    return f"test::user-{identifier}"


def _register_and_snapshot(test_domain, identifier, *, extra_events=0):
    """Persist a registered, activated User with ``extra_events`` renames, then snapshot it."""
    repo = test_domain.repository_for(User)
    with UnitOfWork():
        user = User.register(
            user_id=identifier, name="John Doe", email="john@example.com"
        )
        user.activate()
        repo.add(user)

    for i in range(extra_events):
        with UnitOfWork():
            user = repo.get(identifier)
            user.change_name(f"John Doe {i}")
            repo.add(user)

    test_domain.create_snapshot(User, identifier)
    store = test_domain.event_store._adapter
    snapshot = store.get_last_stream_message(_snapshot_stream(identifier))
    assert snapshot is not None, "Precondition: a valid snapshot must exist"
    return store, snapshot["data"]


def _write_stale_snapshot(store, identifier, data):
    """Overwrite the snapshot stream with a payload the current schema rejects.

    ``get_last_stream_message`` returns the newest snapshot row, so this drifted row
    is the one the load path reads.
    """
    store.write_message(_snapshot_stream(identifier), "SNAPSHOT", data)


def _discard_records(caplog, identifier):
    return [
        r
        for r in caplog.records
        if r.name == "protean.snapshot"
        and r.getMessage() == "snapshot_discarded"
        and getattr(r, "aggregate_id", None) == identifier
    ]


# A snapshot has no schema version. No upcaster runs on it when the store loads it.
# Pydantic rejects an older snapshot after a field is renamed, removed or added as
# required. A new optional field leaves an older snapshot valid. The load path
# replays the event stream after a rejection, because the stream holds the full
# history.
class TestStaleSnapshotRecovers:
    @pytest.mark.eventstore
    def test_removed_field_loads_by_replay(self, test_domain, caplog):
        """``extra="forbid"`` rejects the field the class no longer declares."""
        identifier = str(uuid4())
        store, data = _register_and_snapshot(test_domain, identifier)
        _write_stale_snapshot(store, identifier, {**data, "obsolete_field": "x"})

        with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
            user = test_domain.event_store.load_aggregate(User, identifier)

        assert user is not None
        assert user.name == "John Doe"
        assert user.email == "john@example.com"
        assert user.status == "ACTIVE"
        assert len(_discard_records(caplog, identifier)) == 1

    @pytest.mark.eventstore
    def test_renamed_field_loads_by_replay(self, test_domain, caplog):
        """The snapshot holds the old key and lacks the new one, so the unknown key and the missing required field both raise ``ValidationError``."""
        identifier = str(uuid4())
        store, data = _register_and_snapshot(test_domain, identifier)
        renamed = {k: v for k, v in data.items() if k != "name"}
        renamed["full_name"] = data["name"]
        _write_stale_snapshot(store, identifier, renamed)

        with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
            user = test_domain.event_store.load_aggregate(User, identifier)

        assert user is not None
        assert user.name == "John Doe"
        assert len(_discard_records(caplog, identifier)) == 1

    @pytest.mark.eventstore
    def test_newly_required_field_loads_by_replay(self, test_domain, caplog):
        """The snapshot lacks a field the class now requires, which raises ``ValidationError``."""
        identifier = str(uuid4())
        store, data = _register_and_snapshot(test_domain, identifier)
        missing = {k: v for k, v in data.items() if k != "email"}
        _write_stale_snapshot(store, identifier, missing)

        with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
            user = test_domain.event_store.load_aggregate(User, identifier)

        assert user is not None
        assert user.email == "john@example.com"
        assert len(_discard_records(caplog, identifier)) == 1

    @pytest.mark.eventstore
    def test_discard_record_names_the_aggregate_and_reason(self, test_domain, caplog):
        identifier = str(uuid4())
        store, data = _register_and_snapshot(test_domain, identifier)
        _write_stale_snapshot(store, identifier, {**data, "obsolete_field": "x"})

        with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
            test_domain.event_store.load_aggregate(User, identifier)

        records = _discard_records(caplog, identifier)
        assert len(records) == 1
        record = records[0]
        assert record.levelno == logging.WARNING
        assert record.aggregate == "User"
        assert record.reason

    @pytest.mark.eventstore
    def test_at_version_stale_snapshot_recovers(self, test_domain, caplog):
        # The temporal-query load path also discards a stale snapshot and replays from
        # the start up to the requested version.
        identifier = str(uuid4())
        store, data = _register_and_snapshot(test_domain, identifier, extra_events=2)
        # The snapshot is usable for this query only when its version does not
        # exceed the requested version, so target exactly the snapshot version.
        snapshot_version = data["_version"]
        _write_stale_snapshot(store, identifier, {**data, "obsolete_field": "x"})

        with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
            user = test_domain.event_store.load_aggregate(
                User, identifier, at_version=snapshot_version
            )

        assert user is not None
        assert user._version == snapshot_version
        assert len(_discard_records(caplog, identifier)) == 1

    @pytest.mark.eventstore
    def test_replay_includes_events_after_the_snapshot(self, test_domain, caplog):
        identifier = str(uuid4())
        store, data = _register_and_snapshot(test_domain, identifier)
        # This rename follows the snapshot, so only a replay from position 0 reaches it.
        repo = test_domain.repository_for(User)
        with UnitOfWork():
            user = repo.get(identifier)
            user.change_name("Jane Smith")
            repo.add(user)
        _write_stale_snapshot(store, identifier, {**data, "obsolete_field": "x"})

        with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
            loaded = test_domain.event_store.load_aggregate(User, identifier)

        assert loaded is not None
        assert loaded.name == "Jane Smith"
        assert loaded.email == "john@example.com"
        assert loaded.status == "ACTIVE"
        assert len(_discard_records(caplog, identifier)) == 1

    @pytest.mark.eventstore
    def test_at_version_replays_past_the_snapshot_version(self, test_domain, caplog):
        identifier = str(uuid4())
        repo = test_domain.repository_for(User)
        with UnitOfWork():
            user = User.register(
                user_id=identifier, name="John Doe", email="john@example.com"
            )
            user.activate()
            repo.add(user)
        # Snapshot at this version, then add later events so the snapshot is
        # intermediate rather than at the stream head.
        test_domain.create_snapshot(User, identifier)
        store = test_domain.event_store._adapter
        valid = store.get_last_stream_message(_snapshot_stream(identifier))["data"]
        snapshot_version = valid["_version"]
        for i in range(3):
            with UnitOfWork():
                user = repo.get(identifier)
                user.change_name(f"Rename {i}")
                repo.add(user)

        _write_stale_snapshot(store, identifier, {**valid, "obsolete_field": "x"})
        target = snapshot_version + 2

        with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
            user = test_domain.event_store.load_aggregate(
                User, identifier, at_version=target
            )

        assert user is not None
        assert user._version == target
        assert len(_discard_records(caplog, identifier)) == 1

    @pytest.mark.eventstore
    def test_stale_snapshot_without_events_returns_none(self, test_domain, caplog):
        identifier = str(uuid4())
        store = test_domain.event_store._adapter
        _write_stale_snapshot(
            store,
            identifier,
            {"user_id": identifier, "obsolete_field": "x", "_version": 0},
        )

        with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
            result = test_domain.event_store.load_aggregate(User, identifier)

        assert result is None
        assert len(_discard_records(caplog, identifier)) == 1


class TestSnapshotThatBreaksAnInvariant:
    @pytest.mark.eventstore
    @pytest.mark.parametrize("past_version", [False, True], ids=["latest", "past"])
    def test_it_is_discarded_and_every_event_is_replayed(
        self, test_domain, caplog, past_version
    ):
        identifier = str(uuid4())
        store, data = _register_and_snapshot(test_domain, identifier, extra_events=2)
        _write_stale_snapshot(store, identifier, {**data, "name": "RESERVED"})
        at_version = data["_version"] if past_version else None

        with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
            user = test_domain.event_store.load_aggregate(
                User, identifier, at_version=at_version
            )

        assert user.to_dict() == data
        assert user.name == "John Doe 1"
        records = _discard_records(caplog, identifier)
        assert len(records) == 1
        assert "is reserved" in records[0].reason


class Phone(ValueObject):
    digits: str = field(max_length=5)


class ContactAdded(Event, part_of="Contact"):
    contact_id: Identifier(required=True)


class NamedContactAdded(Event, part_of="NamedContact"):
    contact_id: Identifier(required=True)


with pytest.warns(RemovedInProtean021Warning):

    class Contact(Aggregate, event_sourced=True):
        contact_id: Identifier(identifier=True)
        phones: list[Phone] = field(default_factory=list)

        @field_validator("phones", mode="before")
        @classmethod
        def drop_empty_phones(cls, value: list) -> list:
            return [phone for phone in value if phone]

        @apply
        def added(self, event: ContactAdded):
            self.contact_id = event.contact_id
            self.phones = [Phone(digits="12345")]


class NamedContact(Aggregate, event_sourced=True):
    contact_id: Identifier(identifier=True)
    phone = ValueObjectField(Phone)

    def __init__(self, contact_id=None, phone=None, _version=-1):
        super().__init__(contact_id=contact_id, phone=phone, _version=_version)

    @apply
    def added(self, event: NamedContactAdded):
        self.contact_id = event.contact_id
        self.phone = Phone(digits="12345")


class TestSnapshotThatFailsInTheClassesOwnCode:
    """A nested value fails a check, and code of the aggregate class cannot run without it."""

    @pytest.mark.eventstore
    @pytest.mark.parametrize("past_version", [False, True], ids=["latest", "past"])
    @pytest.mark.parametrize(
        ("aggregate_cls", "event_cls", "bad"),
        [
            (Contact, ContactAdded, {"phones": [{"digits": "123456"}]}),
            (NamedContact, NamedContactAdded, {"phone": {"digits": "123456"}}),
        ],
        ids=["validator", "named-parameters"],
    )
    def test_it_is_discarded_and_every_event_is_replayed(
        self, test_domain, caplog, aggregate_cls, event_cls, bad, past_version
    ):
        test_domain.register(Phone)
        test_domain.register(aggregate_cls)
        test_domain.register(event_cls)
        test_domain.init(traverse=False)
        identifier = str(uuid4())
        contact = aggregate_cls(contact_id=identifier)
        contact.raise_(event_cls(contact_id=identifier))
        test_domain.repository_for(aggregate_cls).add(contact)
        store = test_domain.event_store._adapter
        store.write_message(
            f"{aggregate_cls.meta_.stream_category}:snapshot-{identifier}",
            "SNAPSHOT",
            {"contact_id": identifier, "_version": 0, **bad},
        )

        with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
            loaded = test_domain.event_store.load_aggregate(
                aggregate_cls, identifier, at_version=0 if past_version else None
            )

        phones = loaded.phones if aggregate_cls is Contact else [loaded.phone]
        assert phones == [Phone(digits="12345")]
        records = _discard_records(caplog, identifier)
        assert len(records) == 1
        assert "at most 5 characters" in records[0].reason


class TestSnapshotState:
    @pytest.mark.eventstore
    def test_the_load_matches_the_state_after_the_last_event(self, test_domain, caplog):
        identifier = str(uuid4())
        _, data = _register_and_snapshot(test_domain, identifier)
        repo = test_domain.repository_for(User)
        for name in ("Jane", "June"):
            with UnitOfWork():
                user = repo.get(identifier)
                user.change_name(name)
                repo.add(user)
        version = data["_version"]

        with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
            store = test_domain.event_store
            latest = store.load_aggregate(User, identifier)
            past = store.load_aggregate(User, identifier, at_version=version + 1)

        assert latest.to_dict() == {**data, "name": "June", "_version": version + 2}
        assert past.to_dict() == {**data, "name": "Jane", "_version": version + 1}
        assert _discard_records(caplog, identifier) == []

    @pytest.mark.eventstore
    def test_a_field_added_with_a_default_is_filled(self, test_domain, caplog):
        identifier = str(uuid4())
        store, data = _register_and_snapshot(test_domain, identifier)
        older = {key: value for key, value in data.items() if key != "retries"}
        # Only the snapshot holds this name, so it shows that the load used it.
        _write_stale_snapshot(store, identifier, {**older, "name": "From Snapshot"})

        with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
            user = test_domain.event_store.load_aggregate(User, identifier)

        assert user.retries == 3
        assert user.name == "From Snapshot"
        assert _discard_records(caplog, identifier) == []


class Part(Aggregate):
    label: str = "part"
    made_at: datetime.datetime = timestamp(on="create")


PartLabel = value_object_from_entity(Part, name="PartLabel", exclude={"made_at"})


class BoxOpened(Event, part_of="Box"):
    box_id: Identifier(required=True)


class Box(Aggregate, event_sourced=True):
    """A class with a ``from_dict`` of its own, as 0.18 allowed."""

    box_id: Identifier(identifier=True)
    opened: int = 0
    label = ValueObjectField(PartLabel)

    @classmethod
    def from_dict(cls, data):
        raise AssertionError("a load calls no from_dict of the class")

    @apply
    def on_opened(self, event: BoxOpened):
        self.box_id = event.box_id
        self.opened = (self.opened or 0) + 1
        self.label = PartLabel(id="p-1", label="lid")


@pytest.fixture
def box(test_domain):
    """Store an aggregate of one event with its snapshot, and return its identifier."""
    test_domain.register(Part)
    test_domain.register(PartLabel)
    test_domain.register(Box)
    test_domain.register(BoxOpened)
    test_domain.init(traverse=False)
    identifier = str(uuid4())
    box = Box(box_id=identifier)
    box.raise_(BoxOpened(box_id=identifier))
    test_domain.repository_for(Box).add(box)
    test_domain.create_snapshot(Box, identifier)
    return identifier


@pytest.mark.eventstore
@pytest.mark.parametrize("past_version", [False, True], ids=["latest", "past"])
class TestSnapshotOfAClassWithItsOwnFromDict:
    def test_the_load_uses_the_snapshot(self, test_domain, caplog, box, past_version):
        with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
            loaded = test_domain.event_store.load_aggregate(
                Box, box, at_version=0 if past_version else None
            )

        assert (loaded.opened, loaded._version) == (1, 0)
        # The value object leaves out the time field of its source class.
        assert loaded.label == PartLabel(id="p-1", label="lid")
        assert _discard_records(caplog, box) == []

    @pytest.mark.parametrize(
        "version", [None, "0", True, ...], ids=["none", "text", "bool", "absent"]
    )
    def test_a_snapshot_without_a_usable_version_is_discarded(
        self, test_domain, caplog, box, version, past_version
    ):
        store = test_domain.event_store._adapter
        stream = f"{Box.meta_.stream_category}:snapshot-{box}"
        data = dict(store.get_last_stream_message(stream)["data"])
        del data["_version"]
        if version is not ...:
            data["_version"] = version
        store.write_message(stream, "SNAPSHOT", data)

        with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
            loaded = test_domain.event_store.load_aggregate(
                Box, box, at_version=0 if past_version else None
            )

        assert (loaded.opened, loaded._version) == (1, 0)
        [record] = _discard_records(caplog, box)
        assert "_version" in record.reason


class TestValidSnapshotKeepsFastPath:
    @pytest.mark.eventstore
    def test_valid_snapshot_not_discarded(self, test_domain, caplog):
        identifier = str(uuid4())
        _register_and_snapshot(test_domain, identifier, extra_events=3)
        store = test_domain.event_store

        with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
            user = store.load_aggregate(User, identifier)

        assert user is not None
        assert _discard_records(caplog, identifier) == []

    @pytest.mark.eventstore
    def test_valid_snapshot_does_not_replay_whole_stream(self, test_domain):
        identifier = str(uuid4())
        _, data = _register_and_snapshot(test_domain, identifier, extra_events=3)
        store = test_domain.event_store
        snapshot_version = data["_version"]

        service = test_domain.event_store
        with patch.object(service, "_read_raw", wraps=service._read_raw) as spy:
            store.load_aggregate(User, identifier)

        aggregate_reads = [
            call
            for call in spy.call_args_list
            if call.args and call.args[0] == _aggregate_stream(identifier)
        ]
        assert len(aggregate_reads) == 1
        assert aggregate_reads[0].kwargs.get("position") == snapshot_version + 1


class TestStaleSnapshotSelfHeals:
    @pytest.mark.eventstore
    def test_next_load_uses_rebuilt_snapshot(self, test_domain, caplog):
        """The load writes a fresh snapshot once the event count meets the threshold."""
        identifier = str(uuid4())
        threshold = test_domain.config["snapshot_threshold"]
        store, data = _register_and_snapshot(
            test_domain, identifier, extra_events=threshold
        )
        _write_stale_snapshot(store, identifier, {**data, "obsolete_field": "x"})

        with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
            test_domain.event_store.load_aggregate(User, identifier)
        assert len(_discard_records(caplog, identifier)) == 1

        caplog.clear()
        with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
            user = test_domain.event_store.load_aggregate(User, identifier)

        assert user is not None
        assert _discard_records(caplog, identifier) == []
        rebuilt = store.get_last_stream_message(_snapshot_stream(identifier))
        assert "obsolete_field" not in rebuilt["data"]

    @pytest.mark.eventstore
    def test_below_threshold_rediscards_without_rebuilding(self, test_domain, caplog):
        identifier = str(uuid4())
        # Two events, below the default snapshot threshold.
        store, data = _register_and_snapshot(test_domain, identifier)
        _write_stale_snapshot(store, identifier, {**data, "obsolete_field": "x"})

        with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
            test_domain.event_store.load_aggregate(User, identifier)
            test_domain.event_store.load_aggregate(User, identifier)

        assert len(_discard_records(caplog, identifier)) == 2
        current = store.get_last_stream_message(_snapshot_stream(identifier))
        assert "obsolete_field" in current["data"]


class TestFullReplayPaging:
    # A discarded snapshot's aggregate can hold more events than one read returns.
    # ``_read_raw`` is patched to reach a full-page boundary without writing a full
    # page of real events, which is the only cheap way to exercise the loop.

    @pytest.mark.eventstore
    def test_read_stream_fully_pages_past_the_page_size(self, test_domain):
        store = test_domain.event_store
        page1 = [{"position": i} for i in range(1000)]
        page2 = [{"position": i} for i in range(1000, 1500)]

        with patch.object(
            test_domain.event_store, "_read_raw", side_effect=[page1, page2]
        ) as spy:
            rows = store._read_stream_fully("test::user-x")

        assert len(rows) == 1500
        assert spy.call_count == 2
        assert spy.call_args_list[1].kwargs["position"] == 1000

    @pytest.mark.eventstore
    def test_read_stream_fully_stops_on_empty_page(self, test_domain):
        store = test_domain.event_store
        page1 = [{"position": i} for i in range(1000)]

        with patch.object(
            test_domain.event_store, "_read_raw", side_effect=[page1, []]
        ) as spy:
            rows = store._read_stream_fully("test::user-x")

        assert len(rows) == 1000
        assert spy.call_count == 2

    @pytest.mark.eventstore
    def test_read_stream_fully_bounds_to_max_rows(self, test_domain):
        # A temporal query reads only a prefix, so the last request shrinks to stay
        # within ``max_rows``.
        store = test_domain.event_store

        def fake_read(stream, position=0, limit=1000):
            # An adapter that honors ``limit`` over an endless stream.
            return [{"position": position + k} for k in range(limit)]

        with patch.object(
            test_domain.event_store, "_read_raw", side_effect=fake_read
        ) as spy:
            rows = store._read_stream_fully("test::user-x", max_rows=1500)

        assert len(rows) == 1500
        assert [c.kwargs["limit"] for c in spy.call_args_list] == [1000, 500]

    @pytest.mark.eventstore
    def test_read_stream_fully_starts_at_given_position(self, test_domain):
        store = test_domain.event_store
        # The 250 rows fit in one page.
        page = [{"position": i} for i in range(50, 300)]

        with patch.object(
            test_domain.event_store, "_read_raw", side_effect=[page]
        ) as spy:
            rows = store._read_stream_fully("test::user-x", start_position=50)

        assert len(rows) == 250
        assert spy.call_count == 1
        assert spy.call_args_list[0].kwargs["position"] == 50
