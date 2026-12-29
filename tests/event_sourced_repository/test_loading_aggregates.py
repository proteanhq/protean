from uuid import uuid4

import pytest

from protean import Aggregate, Command, CommandHandler, Event
from protean.core.aggregate import apply
from protean.exceptions import IncorrectUsageError, ObjectNotFoundError
from protean.fields import auto
from protean.utils.globals import current_domain
from protean.utils.mixins import handle


class Register(Command, part_of="User"):
    user_id: str | None = None
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None


class ChangeAddress(Command, part_of="User"):
    user_id: str | None = None
    address: str | None = None


class Registered(Event, part_of="User"):
    user_id: str | None = None
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None


class AddressChanged(Event, part_of="User"):
    user_id: str | None = None
    address: str | None = None


class User(Aggregate, event_sourced=True):
    user_id: str = auto(identifier=True)
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None
    address: str | None = None

    is_registered: bool | None = None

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
        if address != self.address:
            self.raise_(AddressChanged(user_id=self.user_id, address=address))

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


class UserCommandHandler(CommandHandler, part_of=User):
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


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.register(User)
    test_domain.register(Register)
    test_domain.register(Registered)
    test_domain.register(ChangeAddress)
    test_domain.register(AddressChanged)
    test_domain.register(UserCommandHandler)
    test_domain.init(traverse=False)


@pytest.mark.eventstore
def test_fetching_non_existing_aggregates(test_domain):
    with pytest.raises(ObjectNotFoundError) as exc:
        current_domain.repository_for(User).get("foobar")

    assert exc is not None
    assert exc.value.args[0] == "`User` object with identifier foobar does not exist."


@pytest.mark.eventstore
def test_get_raises_when_event_store_not_configured(test_domain):
    # Force the backing store to None to exercise the guard in ``get``.
    test_domain.event_store._adapter = None

    with pytest.raises(IncorrectUsageError, match="Event store is not configured"):
        current_domain.repository_for(User).get("foobar")


@pytest.mark.eventstore
def test_loading_aggregates_from_first_event(test_domain):
    identifier = str(uuid4())
    UserCommandHandler().register_user(
        Register(
            user_id=identifier,
            email="john.doe@example.com",
            name="John Doe",
            password_hash="hash",
        )
    )

    user = current_domain.repository_for(User).get(identifier)

    assert user is not None
    assert user == User(
        user_id=identifier,
        email="john.doe@example.com",
        name="John Doe",
        password_hash="hash",
        is_registered=True,
    )

    # Only the handler for the first event sets `is_registered`.
    assert user.is_registered is True

    assert user._version == 0


@pytest.mark.eventstore
def test_loading_aggregates_from_multiple_events(test_domain):
    identifier = str(uuid4())
    UserCommandHandler().register_user(
        Register(
            user_id=identifier,
            email="john.doe@example.com",
            name="John Doe",
            password_hash="hash",
        )
    )

    UserCommandHandler().change_address(
        ChangeAddress(
            user_id=identifier,
            address="foobar",
        )
    )

    user = current_domain.repository_for(User).get(identifier)

    assert user is not None
    assert user == User(
        user_id=identifier,
        email="john.doe@example.com",
        name="John Doe",
        password_hash="hash",
        address="foobar",
        is_registered=True,
    )

    assert user.is_registered is True

    assert user._version == 1
