import datetime

import pytest

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Event,
    EventHandler,
    EventSourcedRepository,
    ProcessManager,
    Projection,
    Projector,
)
from protean.core.projector import on
from protean.domain import Domain
from protean.domain.routing import MessageRouter
from protean.exceptions import ConfigurationError
from protean.fields import auto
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


class Sent(Event, part_of=Email):
    email: str | None = None
    sent_at: datetime.datetime | None = None


class Register(Command, part_of=User):
    id: str | None = None
    email: str | None = None


class Activate(Command, part_of=User):
    id: str | None = None


class UnknownCommand(Command):
    foo: str | None = None


class UserEventHandler(EventHandler, part_of=User):
    @handle(Registered)
    def send_activation_email(self, event: Registered) -> None:
        pass

    @handle(Activated)
    def provision_user(self, event: Activated) -> None:
        pass


class EmailEventHandler(EventHandler, part_of=Email):
    @handle(Sent)
    def record_sent_email(self, event: Sent) -> None:
        pass


class UserMetrics(EventHandler, part_of=User):
    @handle(Registered)
    def count_registrations(self, event: Registered) -> None:
        pass


class AllEventsHandler(EventHandler, stream_category="$all"):
    @handle("$any")
    def universal_handler(self, event: Event) -> None:
        pass


class UserAuditHandler(EventHandler, part_of=User):
    @handle("$any")
    def audit(self, event: Event) -> None:
        pass


class UserCommandHandler(CommandHandler, part_of=User):
    @handle(Register)
    def register(self, command: Register) -> None:
        pass


class UserReport(Projection):
    id: str = auto(identifier=True)
    email: str | None = None


class EmailReport(Projection):
    id: str = auto(identifier=True)
    email: str | None = None


class UserReportProjector(Projector, projector_for=UserReport, aggregates=[User]):
    @on(Registered)
    def on_registered(self, event: Registered) -> None:
        pass


class OnboardingPM(ProcessManager, stream_categories=["test::user"]):
    user_id: str | None = None

    @handle(Registered, start=True, correlate="id")
    def on_registered(self, event: Registered) -> None:
        self.user_id = event.id


class ExternalRegistered(Event):
    foo: str | None = None


class ExternalHandler(EventHandler, part_of=Email):
    @handle(ExternalRegistered)
    def on_external(self, event: ExternalRegistered) -> None:
        pass


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.register(User)
    test_domain.register(Registered)
    test_domain.register(Activated)
    test_domain.register(Register)
    test_domain.register(Activate)
    test_domain.register(Email)
    test_domain.register(Sent)
    test_domain.register(UserEventHandler)
    test_domain.register(EmailEventHandler)
    test_domain.register(UserCommandHandler)


class TestEventRouting:
    def test_internal_events_route_to_their_stream_handlers(self, test_domain):
        test_domain.init(traverse=False)

        router = test_domain._router
        assert router.handlers_for(Registered()) == {UserEventHandler}
        assert router.handlers_for(Sent()) == {EmailEventHandler}

    def test_all_stream_handler_is_returned_for_every_internal_event(self, test_domain):
        test_domain.register(AllEventsHandler)
        test_domain.init(traverse=False)

        router = test_domain._router
        assert router.handlers_for(Registered()) == {
            UserEventHandler,
            AllEventsHandler,
        }
        assert router.handlers_for(Sent()) == {EmailEventHandler, AllEventsHandler}

    def test_part_of_any_handler_stays_on_its_aggregate_stream(self, test_domain):
        test_domain.register(UserAuditHandler)
        test_domain.init(traverse=False)

        router = test_domain._router
        assert router.handlers_for(Activated()) == {UserEventHandler, UserAuditHandler}
        assert router.handlers_for(Sent()) == {EmailEventHandler}

    def test_external_event_routes_by_type_plus_all_stream(self, test_domain):
        test_domain.register_external_event(
            ExternalRegistered, "Bar.ExternalRegistered.v1"
        )
        test_domain.register(ExternalHandler)
        test_domain.register(AllEventsHandler)
        test_domain.register(UserAuditHandler)
        test_domain.init(traverse=False)

        assert test_domain._router.handlers_for(ExternalRegistered(foo="x")) == {
            ExternalHandler,
            AllEventsHandler,
        }

    def test_process_manager_routes_on_its_stream_categories(self, test_domain):
        test_domain.register(OnboardingPM)
        test_domain.init(traverse=False)

        router = test_domain._router
        assert router.handlers_for(Registered()) == {UserEventHandler, OnboardingPM}
        assert router.handlers_for(Sent()) == {EmailEventHandler}

    def test_domain_handlers_for_reads_the_router(self, test_domain):
        test_domain.register(UserMetrics)
        test_domain.init(traverse=False)

        assert test_domain.handlers_for(Registered()) == {
            UserEventHandler,
            UserMetrics,
        }


class TestProjectorRouting:
    def test_projectors_for_returns_the_projection_projector(self, test_domain):
        test_domain.register(UserReport)
        test_domain.register(EmailReport)
        test_domain.register(UserReportProjector)
        test_domain.init(traverse=False)

        assert test_domain._router.projectors_for(UserReport) == {UserReportProjector}
        assert test_domain.projectors_for(UserReport) == {UserReportProjector}
        assert test_domain._router.projectors_for(EmailReport) == set()
        assert UserReportProjector in test_domain.handlers_for(Registered())


class TestCommandRouting:
    def test_command_routes_to_its_handler(self, test_domain):
        test_domain.init(traverse=False)

        assert test_domain._router.command_handler_for(Register()) is UserCommandHandler
        assert test_domain.command_handler_for(Register()) is UserCommandHandler

    def test_command_without_a_handler_method_returns_none(self, test_domain):
        test_domain.init(traverse=False)

        assert test_domain._router.command_handler_for(Activate()) is None

    def test_command_without_part_of_raises(self, test_domain):
        test_domain.init(traverse=False)

        with pytest.raises(ConfigurationError) as exc:
            test_domain._router.command_handler_for(UnknownCommand)

        assert exc.value.args[0] == (
            "Command `UnknownCommand` needs to be associated with an aggregate"
        )

    def test_command_instance_without_part_of_raises(self, test_domain, monkeypatch):
        test_domain.init(traverse=False)
        command = Register()
        monkeypatch.setattr(Register.meta_, "part_of", None)

        with pytest.raises(ConfigurationError) as exc:
            test_domain._router.command_handler_for(command)

        assert exc.value.args[0] == (
            "Command `Register` needs to be associated with an aggregate"
        )


class TestEmptyRouter:
    def test_router_without_registry_has_no_routes(self, test_domain):
        # Messages need a `__type__` to be constructed; `init()` is not called.
        test_domain._set_and_record_event_and_command_type()
        router = MessageRouter()

        assert router.handlers_for(Registered()) == set()
        assert router.projectors_for(UserReport) == set()
        assert router.command_handler_for(Register()) is None

    def test_domain_before_init_has_no_routes(self, test_domain):
        # A separate domain with routable elements registered and no `init()`.
        test_domain.close()
        domain = Domain(name="Uninitialized")
        try:
            domain.register(User)
            domain.register(Registered)
            domain.register(Register)
            domain.register(UserEventHandler)
            domain.register(UserCommandHandler)
            # Messages need a `__type__` to be constructed; `init()` is not called.
            domain._set_and_record_event_and_command_type()

            assert domain._router.handlers_for(Registered()) == set()
            assert domain._router.command_handler_for(Register()) is None
        finally:
            domain.close()


class TestReinitialization:
    def test_reinit_builds_a_fresh_router(self, test_domain):
        test_domain.init(traverse=False)
        before = test_domain._router
        assert before.handlers_for(Registered()) == {UserEventHandler}

        test_domain.register(UserMetrics)
        test_domain.init(traverse=False)

        after = test_domain._router
        assert after is not before
        assert after.handlers_for(Registered()) == {UserEventHandler, UserMetrics}
        # The old router was not changed in place.
        assert before.handlers_for(Registered()) == {UserEventHandler}

    def test_reinit_drops_a_route_that_left_the_registry(self, test_domain):
        test_domain.register(UserMetrics)
        test_domain.init(traverse=False)
        assert test_domain.handlers_for(Registered()) == {
            UserEventHandler,
            UserMetrics,
        }

        test_domain.registry._reset()
        test_domain.register(User)
        test_domain.register(Registered)
        test_domain.register(UserEventHandler)
        test_domain.init(traverse=False)

        assert test_domain.handlers_for(Registered()) == {UserEventHandler}


class TestEventSourcedRepository:
    def test_repository_for_event_sourced_aggregate(self, test_domain):
        test_domain.init(traverse=False)

        repository = test_domain.repository_for(User)
        assert isinstance(repository, EventSourcedRepository)
        assert repository.meta_.part_of is User

        direct = test_domain._event_sourced_repository_for(Email)
        assert isinstance(direct, EventSourcedRepository)
        assert direct.meta_.part_of is Email


class TestEventStoreHoldsNoRouting:
    @pytest.mark.parametrize(
        "name",
        [
            "handlers_for",
            "projectors_for",
            "command_handler_for",
            "repository_for",
            "_initialize_event_streams",
            "_initialize_command_streams",
            "_event_streams",
            "_command_streams",
            "_projectors",
        ],
    )
    def test_event_store_has_no_routing_attribute(self, test_domain, name):
        test_domain.init(traverse=False)

        assert not hasattr(test_domain.event_store, name)
