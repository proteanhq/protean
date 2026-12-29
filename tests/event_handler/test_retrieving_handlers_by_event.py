import datetime

import pytest

from protean import Aggregate, Event, EventHandler
from protean.utils.mixins import handle


class User(Aggregate, event_sourced=True):
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None


class Email(Aggregate, event_sourced=True):
    email: str | None = None
    sent_at: datetime.datetime | None = None


class Registered(Event, part_of=User):
    id: str | None = None
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None


class Activated(Event, part_of=User):
    id: str | None = None
    activated_at: datetime.datetime | None = None


class Renamed(Event, part_of=User):
    id: str | None = None
    name: str | None = None


class Sent(Event, part_of=Email):
    email: str | None = None
    sent_at: datetime.datetime | None = None


class UserEventHandler(EventHandler, part_of=User):
    @handle(Registered)
    def send_activation_email(self, event: Registered) -> None:
        pass

    @handle(Activated)
    def provision_user(self, event: Activated) -> None:
        pass

    @handle(Activated)
    def send_welcome_email(self, event: Activated) -> None:
        pass


class EmailEventHandler(EventHandler, part_of=Email):
    @handle(Sent)
    def record_sent_email(self, event: Sent) -> None:
        pass


class UserMetrics(EventHandler, part_of=User):
    @handle(Registered)
    def count_registrations(self, _: Event) -> None:
        pass


class AllEventsHandler(EventHandler, stream_category="$all"):
    @handle("$any")
    def universal_handler(self, _: Event) -> None:
        pass


class UserAuditHandler(EventHandler, part_of=User):
    """Handle every event on one aggregate's stream through `$any`.

    ``part_of`` scopes the handler, and ``_handlers`` keys it under ``"$any"``.
    """

    @handle("$any")
    def audit(self, _: Event) -> None:
        pass


class ExternalEvent(Event):
    foo: str | None = None


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(Registered)
    test_domain.register(Activated)
    test_domain.register(Renamed)
    test_domain.register(UserEventHandler)
    test_domain.register(UserMetrics)
    test_domain.register(Email)
    test_domain.register(Sent)
    test_domain.register(EmailEventHandler)


def test_retrieving_handler_by_event(test_domain):
    test_domain.init(traverse=False)
    assert test_domain.handlers_for(Registered()) == {UserEventHandler, UserMetrics}
    assert test_domain.handlers_for(Sent()) == {EmailEventHandler}


def test_dispatching_an_unhandled_event_leaves_the_handler_map_unchanged(test_domain):
    """Dispatching an unhandled event adds no key to the handler map (#2448)."""
    test_domain.init(traverse=False)
    renamed = Renamed()
    assert test_domain.handlers_for(renamed) == set()

    assert UserMetrics._handle(renamed) is None

    assert set(UserMetrics._handlers) == {Registered.__type__}
    assert test_domain.handlers_for(renamed) == set()
    assert test_domain.handlers_for(Activated()) == {UserEventHandler}


def test_that_all_streams_handler_is_returned(test_domain):
    test_domain.register(AllEventsHandler)
    test_domain.init(traverse=False)
    assert test_domain.handlers_for(Renamed()) == {AllEventsHandler}


def test_that_all_streams_handler_is_always_returned_with_other_handlers(test_domain):
    test_domain.register(AllEventsHandler)
    test_domain.init(traverse=False)

    assert test_domain.handlers_for(Registered()) == {
        UserEventHandler,
        UserMetrics,
        AllEventsHandler,
    }
    assert test_domain.handlers_for(Sent()) == {EmailEventHandler, AllEventsHandler}


def test_that_part_of_any_handler_is_returned_for_its_streams_events(test_domain):
    """Synchronous dispatch finds a `$any` handler through ``handlers_for`` (#1023)."""
    test_domain.register(UserAuditHandler)
    test_domain.init(traverse=False)

    assert UserAuditHandler in test_domain.handlers_for(Registered())
    assert UserAuditHandler in test_domain.handlers_for(Activated())
    # `Sent` belongs to the `Email` aggregate.
    assert UserAuditHandler not in test_domain.handlers_for(Sent())


def test_that_part_of_any_handler_is_not_returned_for_external_events(test_domain):
    """An external event takes the slow path and matches on its concrete ``__type__``.

    Honouring `$any` there would send every unrelated event to an
    aggregate-scoped handler. Only `$all`-stream `$any` handlers apply globally.
    """
    test_domain.register(UserAuditHandler)
    test_domain.register_external_event(ExternalEvent, "Bar.ExternalEvent.v1")
    test_domain.init(traverse=False)

    assert UserAuditHandler not in test_domain.handlers_for(ExternalEvent(foo="x"))
