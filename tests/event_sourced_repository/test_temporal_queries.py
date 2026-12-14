import time
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from protean.core.aggregate import BaseAggregate, apply
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.core.event import BaseEvent
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import IncorrectUsageError, ObjectNotFoundError
from protean.fields import Identifier, String
from protean.fields.basic import Boolean
from protean.infra.event_store import _parse_event_time
from protean.port.event_store import SNAPSHOT_TYPE
from protean.utils.globals import current_domain
from protean.utils.mixins import handle


class Register(BaseCommand):
    user_id = Identifier()
    email = String()
    name = String()
    password_hash = String()


class ChangeAddress(BaseCommand):
    user_id = Identifier()
    address = String()


class ChangeName(BaseCommand):
    user_id = Identifier()
    name = String()


class Registered(BaseEvent):
    user_id = Identifier()
    email = String()
    name = String()
    password_hash = String()


class AddressChanged(BaseEvent):
    user_id = Identifier()
    address = String()


class NameChanged(BaseEvent):
    user_id = Identifier()
    name = String()


class User(BaseAggregate):
    user_id = Identifier(identifier=True)
    email = String()
    name = String()
    password_hash = String()
    address = String()

    is_registered = Boolean()

    @classmethod
    def register(cls, command: Register) -> "User":
        user = cls(
            user_id=command.user_id,
            email=command.email,
            name=command.name,
            password_hash=command.password_hash,
        )
        user.raise_(
            Registered(
                user_id=command.user_id,
                email=command.email,
                name=command.name,
                password_hash=command.password_hash,
            )
        )
        return user

    def change_address(self, address: str) -> None:
        self.raise_(AddressChanged(user_id=self.user_id, address=address))

    def change_name(self, name: str) -> None:
        self.raise_(NameChanged(user_id=self.user_id, name=name))

    @apply
    def registered(self, event: Registered) -> None:
        self.user_id = event.user_id
        self.email = event.email
        self.name = event.name
        self.password_hash = event.password_hash
        self.is_registered = True

    @apply
    def address_changed(self, event: AddressChanged) -> None:
        self.address = event.address

    @apply
    def name_changed(self, event: NameChanged) -> None:
        self.name = event.name


class UserCommandHandler(BaseCommandHandler):
    @handle(Register)
    def register_user(self, command: Register) -> None:
        user = User.register(command)
        current_domain.repository_for(User).add(user)

    @handle(ChangeAddress)
    def change_address(self, command: ChangeAddress) -> None:
        user_repo = current_domain.repository_for(User)
        user = user_repo.get(command.user_id)
        user.change_address(command.address)
        user_repo.add(user)

    @handle(ChangeName)
    def change_name(self, command: ChangeName) -> None:
        user_repo = current_domain.repository_for(User)
        user = user_repo.get(command.user_id)
        user.change_name(command.name)
        user_repo.add(user)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User, event_sourced=True)
    test_domain.register(Register, part_of=User)
    test_domain.register(Registered, part_of=User)
    test_domain.register(ChangeAddress, part_of=User)
    test_domain.register(AddressChanged, part_of=User)
    test_domain.register(ChangeName, part_of=User)
    test_domain.register(NameChanged, part_of=User)
    test_domain.register(UserCommandHandler, part_of=User)
    test_domain.init(traverse=False)


def _create_user_with_events(identifier: str) -> None:
    """Persist a user with three events, so its latest version is 2."""
    UserCommandHandler().register_user(
        Register(
            user_id=identifier,
            email="john@example.com",
            name="John Doe",
            password_hash="hash",
        )
    )
    UserCommandHandler().change_address(
        ChangeAddress(user_id=identifier, address="123 Main St")
    )
    UserCommandHandler().change_name(ChangeName(user_id=identifier, name="Jane Doe"))


class TestGetAtVersion:
    @pytest.mark.eventstore
    def test_get_at_version_zero(self):
        identifier = str(uuid4())
        _create_user_with_events(identifier)

        user = current_domain.repository_for(User).get(identifier, at_version=0)

        assert user._version == 0
        assert user.name == "John Doe"
        assert user.email == "john@example.com"
        assert user.is_registered is True
        # Only a later event sets `address`.
        assert user.address is None

    @pytest.mark.eventstore
    def test_get_at_version_intermediate(self):
        identifier = str(uuid4())
        _create_user_with_events(identifier)

        user = current_domain.repository_for(User).get(identifier, at_version=1)

        assert user._version == 1
        # The rename is the third event.
        assert user.name == "John Doe"
        assert user.address == "123 Main St"
        assert user.is_registered is True

    @pytest.mark.eventstore
    def test_get_at_version_latest(self):
        identifier = str(uuid4())
        _create_user_with_events(identifier)

        repo = current_domain.repository_for(User)
        user_current = repo.get(identifier)
        user_at_latest = repo.get(identifier, at_version=user_current._version)

        assert user_at_latest._version == user_current._version
        assert user_at_latest.name == user_current.name
        assert user_at_latest.address == user_current.address

    @pytest.mark.eventstore
    def test_get_at_version_too_high(self):
        identifier = str(uuid4())
        _create_user_with_events(identifier)

        with pytest.raises(ObjectNotFoundError) as exc:
            current_domain.repository_for(User).get(identifier, at_version=100)

        assert "does not have version 100" in str(exc.value)
        assert "Latest version is 2" in str(exc.value)

    @pytest.mark.eventstore
    def test_get_at_version_nonexistent_aggregate(self):
        with pytest.raises(ObjectNotFoundError):
            current_domain.repository_for(User).get("nonexistent-id", at_version=0)

    @pytest.mark.eventstore
    def test_get_at_version_single_event(self):
        identifier = str(uuid4())
        UserCommandHandler().register_user(
            Register(
                user_id=identifier,
                email="solo@example.com",
                name="Solo User",
                password_hash="hash",
            )
        )

        user = current_domain.repository_for(User).get(identifier, at_version=0)

        assert user._version == 0
        assert user.name == "Solo User"
        assert user.is_registered is True


SNAPSHOT_EMAIL = "from-snapshot@example.com"


def _write_marked_snapshot(test_domain, identifier: str, snapshot: dict) -> None:
    # No event sets this email, so a load that returns it started from the
    # snapshot.
    test_domain.event_store._adapter.write_message(
        f"test::user:snapshot-{identifier}",
        SNAPSHOT_TYPE,
        {**snapshot["data"], "email": SNAPSHOT_EMAIL},
    )


class TestGetAtVersionWithSnapshots:
    @pytest.mark.eventstore
    def test_get_at_version_uses_snapshot_when_helpful(self, test_domain):
        """When a snapshot exists at version <= requested, it is leveraged."""
        identifier = str(uuid4())
        repo = current_domain.repository_for(User)

        # The events exceed the snapshot threshold, so the store writes a snapshot.
        UserCommandHandler().register_user(
            Register(
                user_id=identifier,
                email="snap@example.com",
                name="Snap User",
                password_hash="hash",
            )
        )
        for i in range(test_domain.config["snapshot_threshold"] + 1):
            UserCommandHandler().change_name(
                ChangeName(user_id=identifier, name=f"Name {i}")
            )

        snapshot = test_domain.event_store._adapter.get_last_stream_message(
            f"test::user:snapshot-{identifier}"
        )
        assert snapshot is not None
        _write_marked_snapshot(test_domain, identifier, snapshot)

        latest_user = repo.get(identifier)
        user_at_version = repo.get(identifier, at_version=latest_user._version)

        assert user_at_version._version == latest_user._version
        assert user_at_version.name == latest_user.name
        assert user_at_version.email == SNAPSHOT_EMAIL

    @pytest.mark.eventstore
    def test_get_at_version_before_snapshot(self, test_domain):
        identifier = str(uuid4())
        repo = current_domain.repository_for(User)

        UserCommandHandler().register_user(
            Register(
                user_id=identifier,
                email="snap@example.com",
                name="Original Name",
                password_hash="hash",
            )
        )
        for i in range(test_domain.config["snapshot_threshold"] + 1):
            UserCommandHandler().change_name(
                ChangeName(user_id=identifier, name=f"Name {i}")
            )

        snapshot = test_domain.event_store._adapter.get_last_stream_message(
            f"test::user:snapshot-{identifier}"
        )
        assert snapshot is not None

        # Version 0 is older than the snapshot, so the load skips the snapshot.
        user_v0 = repo.get(identifier, at_version=0)

        assert user_v0._version == 0
        assert user_v0.name == "Original Name"


class TestGetAsOf:
    @pytest.mark.eventstore
    def test_get_as_of_after_all_events(self):
        identifier = str(uuid4())
        _create_user_with_events(identifier)

        future = datetime.now(UTC) + timedelta(hours=1)
        user = current_domain.repository_for(User).get(identifier, as_of=future)

        assert user.name == "Jane Doe"
        assert user.address == "123 Main St"
        assert user.is_registered is True
        assert user._version == 2

    @pytest.mark.eventstore
    def test_get_as_of_between_events(self):
        identifier = str(uuid4())

        UserCommandHandler().register_user(
            Register(
                user_id=identifier,
                email="john@example.com",
                name="John Doe",
                password_hash="hash",
            )
        )

        # The pauses keep the cutoff apart from both event timestamps.
        time.sleep(0.05)
        cutoff = datetime.now(UTC)
        time.sleep(0.05)

        UserCommandHandler().change_address(
            ChangeAddress(user_id=identifier, address="123 Main St")
        )

        user = current_domain.repository_for(User).get(identifier, as_of=cutoff)

        assert user._version == 0
        assert user.name == "John Doe"
        assert user.is_registered is True
        assert user.address is None

    @pytest.mark.eventstore
    def test_get_as_of_before_first_event(self):
        identifier = str(uuid4())
        past = datetime.now(UTC) - timedelta(hours=1)

        _create_user_with_events(identifier)

        with pytest.raises(ObjectNotFoundError) as exc:
            current_domain.repository_for(User).get(identifier, as_of=past)

        assert "has no events on or before" in str(exc.value)

    @pytest.mark.eventstore
    def test_get_as_of_nonexistent_aggregate(self):
        future = datetime.now(UTC) + timedelta(hours=1)

        with pytest.raises(ObjectNotFoundError):
            current_domain.repository_for(User).get("nonexistent-id", as_of=future)

    @pytest.mark.eventstore
    def test_get_as_of_with_multiple_cutoffs(self):
        identifier = str(uuid4())

        UserCommandHandler().register_user(
            Register(
                user_id=identifier,
                email="john@example.com",
                name="John Doe",
                password_hash="hash",
            )
        )
        time.sleep(0.05)
        after_register = datetime.now(UTC)
        time.sleep(0.05)

        UserCommandHandler().change_address(
            ChangeAddress(user_id=identifier, address="123 Main St")
        )
        time.sleep(0.05)
        after_address = datetime.now(UTC)
        time.sleep(0.05)

        UserCommandHandler().change_name(
            ChangeName(user_id=identifier, name="Jane Doe")
        )

        repo = current_domain.repository_for(User)

        user_t1 = repo.get(identifier, as_of=after_register)
        assert user_t1._version == 0
        assert user_t1.name == "John Doe"
        assert user_t1.address is None

        user_t2 = repo.get(identifier, as_of=after_address)
        assert user_t2._version == 1
        assert user_t2.name == "John Doe"
        assert user_t2.address == "123 Main St"

    @pytest.mark.eventstore
    def test_get_as_of_bypasses_snapshot(self, test_domain):
        identifier = str(uuid4())

        UserCommandHandler().register_user(
            Register(
                user_id=identifier,
                email="snap@example.com",
                name="Original Name",
                password_hash="hash",
            )
        )

        time.sleep(0.05)
        after_register = datetime.now(UTC)
        time.sleep(0.05)

        for i in range(test_domain.config["snapshot_threshold"] + 1):
            UserCommandHandler().change_name(
                ChangeName(user_id=identifier, name=f"Name {i}")
            )

        snapshot = test_domain.event_store._adapter.get_last_stream_message(
            f"test::user:snapshot-{identifier}"
        )
        assert snapshot is not None

        user = current_domain.repository_for(User).get(identifier, as_of=after_register)
        assert user.name == "Original Name"
        assert user._version == 0


class TestTemporalErrorsAndSafety:
    @pytest.mark.eventstore
    def test_both_params_raises(self):
        identifier = str(uuid4())
        _create_user_with_events(identifier)

        with pytest.raises(IncorrectUsageError) as exc:
            current_domain.repository_for(User).get(
                identifier,
                at_version=0,
                as_of=datetime.now(UTC),
            )

        assert "mutually exclusive" in str(exc.value)

    @pytest.mark.eventstore
    def test_temporal_aggregate_is_read_only(self):
        identifier = str(uuid4())
        _create_user_with_events(identifier)

        user = current_domain.repository_for(User).get(identifier, at_version=0)

        assert user._is_temporal is True

        with pytest.raises(IncorrectUsageError) as exc:
            user.raise_(NameChanged(user_id=user.user_id, name="New Name"))

        assert "read-only" in str(exc.value)

    @pytest.mark.eventstore
    def test_temporal_aggregate_is_temporal_flag_set(self):
        identifier = str(uuid4())
        _create_user_with_events(identifier)

        user_version = current_domain.repository_for(User).get(identifier, at_version=1)
        assert user_version._is_temporal is True

        user_as_of = current_domain.repository_for(User).get(
            identifier, as_of=datetime.now(UTC) + timedelta(hours=1)
        )
        assert user_as_of._is_temporal is True

    @pytest.mark.eventstore
    def test_normal_get_is_not_temporal(self):
        identifier = str(uuid4())
        _create_user_with_events(identifier)

        user = current_domain.repository_for(User).get(identifier)
        assert user._is_temporal is False

    @pytest.mark.eventstore
    def test_temporal_bypasses_identity_map(self):
        identifier = str(uuid4())
        _create_user_with_events(identifier)

        with UnitOfWork():
            repo = current_domain.repository_for(User)

            # Load current version into UoW identity map
            user_current = repo.get(identifier)
            assert user_current._version == 2
            assert user_current.name == "Jane Doe"

            user_v0 = repo.get(identifier, at_version=0)
            assert user_v0._version == 0
            assert user_v0.name == "John Doe"

            user_again = repo.get(identifier)
            assert user_again._version == 2
            assert user_again.name == "Jane Doe"


class TestParseEventTime:
    def test_none_returns_none(self):
        assert _parse_event_time(None) is None

    def test_datetime_passthrough(self):
        now = datetime.now(UTC)
        assert _parse_event_time(now) is now

    def test_iso_string_parsed(self):
        dt = datetime(2026, 2, 20, 12, 0, 0, tzinfo=UTC)
        result = _parse_event_time(dt.isoformat())
        assert result == dt

    def test_unexpected_type_returns_none(self):
        assert _parse_event_time(12345) is None


class TestGetAtVersionSnapshotExact:
    @pytest.mark.eventstore
    def test_snapshot_at_exact_requested_version(self, test_domain):
        """When the snapshot version equals at_version, no extra events are replayed."""
        identifier = str(uuid4())
        repo = current_domain.repository_for(User)

        UserCommandHandler().register_user(
            Register(
                user_id=identifier,
                email="snap@example.com",
                name="Snap User",
                password_hash="hash",
            )
        )
        threshold = test_domain.config["snapshot_threshold"]
        for i in range(threshold):
            UserCommandHandler().change_name(
                ChangeName(user_id=identifier, name=f"Name {i}")
            )

        snapshot = test_domain.event_store._adapter.get_last_stream_message(
            f"test::user:snapshot-{identifier}"
        )
        assert snapshot is not None
        snapshot_version = snapshot["data"]["_version"]
        _write_marked_snapshot(test_domain, identifier, snapshot)
        assert repo.get(identifier)._version > snapshot_version

        user = repo.get(identifier, at_version=snapshot_version)
        assert user._version == snapshot_version
        assert user.name == snapshot["data"]["name"]
        assert user.email == SNAPSHOT_EMAIL


class TestParseEventTimeEdgeCases:
    @pytest.mark.eventstore
    def test_as_of_handles_events_with_string_timestamps(self):
        identifier = str(uuid4())

        UserCommandHandler().register_user(
            Register(
                user_id=identifier,
                email="john@example.com",
                name="John Doe",
                password_hash="hash",
            )
        )

        # The memory adapter stores `time` as an ISO-8601 string in `to_dict()`,
        # so this query reaches the string branch of `_parse_event_time`.
        future = datetime.now(UTC) + timedelta(hours=1)
        user = current_domain.repository_for(User).get(identifier, as_of=future)

        assert user._version == 0
        assert user.name == "John Doe"


class TestAddGuardAndIdentityMap:
    @pytest.mark.eventstore
    def test_add_with_no_events_is_a_noop(self):
        # `_do_add` skips an aggregate with no events. Cached in the identity
        # map, an event-less aggregate would let `get()` find it. An empty Unit
        # of Work would also be committed.
        identifier = str(uuid4())
        repo = current_domain.repository_for(User)

        with UnitOfWork():
            # Constructed directly (no factory) so no events are raised.
            empty_user = User(user_id=identifier, email="x@example.com", name="X")
            assert empty_user._events == []

            repo.add(empty_user)

            # Falls through to the store, where no stream for this id exists.
            with pytest.raises(ObjectNotFoundError):
                repo.get(identifier)

    @pytest.mark.eventstore
    def test_get_within_uow_returns_identity_mapped_instance(self):
        # `_do_get` reads the identity map for a plain `get()` and skips it for
        # a temporal query.
        identifier = str(uuid4())
        repo = current_domain.repository_for(User)

        with UnitOfWork():
            user = User.register(
                Register(
                    user_id=identifier,
                    email="john@example.com",
                    name="John Doe",
                    password_hash="hash",
                )
            )
            # `add` caches `user` in the Unit of Work identity map.
            repo.add(user)

            assert repo.get(identifier) is user
