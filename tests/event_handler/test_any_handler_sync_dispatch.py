from uuid import uuid4

import pytest

from protean import Aggregate, Command, CommandHandler, Event, EventHandler
from protean.core.aggregate import apply
from protean.fields import auto
from protean.utils.globals import current_domain
from protean.utils.mixins import handle

audit_log: list[str] = []


class Register(Command, part_of="User"):
    user_id: str | None = None
    name: str | None = None


class Registered(Event, part_of="User"):
    user_id: str | None = None
    name: str | None = None


class Renamed(Event, part_of="User"):
    user_id: str | None = None
    name: str | None = None


class User(Aggregate, event_sourced=True):
    user_id: str = auto(identifier=True)
    name: str | None = None

    @classmethod
    def register(cls, command: Register) -> "User":
        user = cls(user_id=command.user_id, name=command.name)
        user.raise_(Registered(user_id=command.user_id, name=command.name))
        return user

    @apply
    def registered(self, event: Registered) -> None:
        self.user_id = event.user_id

    @apply
    def renamed(self, event: Renamed) -> None:
        self.name = event.name


class UserCommandHandler(CommandHandler, part_of=User):
    @handle(Register)
    def register_user(self, command: Register) -> None:
        current_domain.repository_for(User).add(User.register(command))


class AuditHandler(EventHandler, part_of=User):
    @handle("$any")
    def on_any(self, event: Event) -> None:
        audit_log.append(event.__class__.__name__)


class RegistrationHandler(EventHandler, part_of=User):
    @handle(Registered)
    def on_registered(self, event: Registered) -> None:
        audit_log.append("specific Registered")

    @handle("$any")
    def on_any(self, event: Event) -> None:
        audit_log.append(f"any {event.__class__.__name__}")


@pytest.mark.eventstore
def test_any_handler_fires_under_sync_dispatch(test_domain):
    """Synchronous dispatch, the default in tests, routes through ``domain.handlers_for`` (#1023)."""
    test_domain.register(User)
    test_domain.register(Register)
    test_domain.register(Registered)
    test_domain.register(UserCommandHandler)
    test_domain.register(AuditHandler)
    test_domain.init(traverse=False)

    audit_log.clear()
    test_domain.process(Register(user_id=str(uuid4()), name="John Doe"))

    assert audit_log == ["Registered"]


@pytest.mark.eventstore
def test_any_handler_receives_only_the_events_no_other_method_handles(test_domain):
    test_domain.register(User)
    test_domain.register(Registered)
    test_domain.register(Renamed)
    test_domain.register(RegistrationHandler)
    test_domain.init(traverse=False)

    audit_log.clear()
    user_id = str(uuid4())
    user = User(user_id=user_id, name="John Doe")
    user.raise_(Registered(user_id=user_id, name="John Doe"))
    user.raise_(Renamed(user_id=user_id, name="Jane Doe"))
    test_domain.repository_for(User).add(user)

    assert audit_log == ["specific Registered", "any Renamed"]
