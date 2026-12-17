import pytest

from protean import Aggregate, Event, EventHandler
from protean.fields import DateTime, Identifier, String
from protean.utils.mixins import handle


class User(Aggregate, event_sourced=True):
    email = String()
    name = String()
    password_hash = String()


class Email(Aggregate, event_sourced=True):
    email = String()
    sent_at = DateTime()


class Registered(Event, part_of=User):
    id = Identifier()
    email = String()
    name = String()
    password_hash = String()


class Activated(Event, part_of=User):
    id = Identifier()
    activated_at = DateTime()


class Renamed(Event, part_of=User):
    id = Identifier()
    name = String()


class Sent(Event, part_of=Email):
    email = String()
    sent_at = DateTime()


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


class AllEventsHandler(EventHandler):
    @handle("$any")
    def universal_handler(self, _: Event) -> None:
        pass


class UserAuditHandler(EventHandler):
    """Handle every event on one aggregate's stream through `$any`.

    ``part_of`` scopes the handler, and ``_handlers`` keys it under ``"$any"``.
    """

    @handle("$any")
    def audit(self, _: Event) -> None:
        pass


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
    test_domain.register(AllEventsHandler, stream_category="$all")
    test_domain.init(traverse=False)
    assert test_domain.handlers_for(Renamed()) == {AllEventsHandler}


def test_that_all_streams_handler_is_always_returned_with_other_handlers(test_domain):
    test_domain.register(AllEventsHandler, stream_category="$all")
    test_domain.init(traverse=False)

    assert test_domain.handlers_for(Registered()) == {
        UserEventHandler,
        UserMetrics,
        AllEventsHandler,
    }
    assert test_domain.handlers_for(Sent()) == {EmailEventHandler, AllEventsHandler}


def test_that_part_of_any_handler_is_returned_for_its_streams_events(test_domain):
    """Synchronous dispatch finds a `$any` handler through ``handlers_for`` (#1023)."""
    test_domain.register(UserAuditHandler, part_of=User)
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

    class ExternalEvent(Event):
        foo = String()

    test_domain.register(UserAuditHandler, part_of=User)
    test_domain.register_external_event(ExternalEvent, "Bar.ExternalEvent.v1")
    test_domain.init(traverse=False)

    assert UserAuditHandler not in test_domain.handlers_for(ExternalEvent(foo="x"))
