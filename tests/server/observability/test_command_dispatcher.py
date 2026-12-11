from uuid import uuid4

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.fields import Identifier, String
from protean.server import Engine
from protean.server.engine import CommandDispatcher
from protean.utils.eventing import Message
from protean.utils.mixins import handle


class User(BaseAggregate):
    id: Identifier(identifier=True)
    email: String()
    name: String()


class Register(BaseCommand):
    user_id: Identifier()
    email: String()


class Activate(BaseCommand):
    user_id: Identifier()


class Deactivate(BaseCommand):
    user_id: Identifier()


register_calls = []
activate_calls = []
handled_errors = []


class UserCommandHandler(BaseCommandHandler):
    @handle(Register)
    def register(self, command: Register) -> None:
        register_calls.append(command)

    @handle(Activate)
    def activate(self, command: Activate) -> str:
        activate_calls.append(command)
        return f"activated:{command.user_id}"

    @classmethod
    def handle_error(cls, exc: Exception, message: Message) -> None:
        handled_errors.append((exc, message))


class FailingCommandHandler(BaseCommandHandler):
    @handle(Deactivate)
    def deactivate(self, command: Deactivate) -> None:
        raise ValueError("Handler failed")


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User, event_sourced=True)
    test_domain.register(Register, part_of=User)
    test_domain.register(Activate, part_of=User)
    test_domain.register(Deactivate, part_of=User)
    test_domain.register(UserCommandHandler, part_of=User)
    test_domain.register(FailingCommandHandler, part_of=User)
    test_domain.init(traverse=False)


@pytest.fixture(autouse=True)
def reset_call_tracking():
    register_calls.clear()
    activate_calls.clear()
    handled_errors.clear()
    yield


class TestCommandDispatcherIdentity:
    def test_name_includes_stream_category(self, test_domain):
        dispatcher = CommandDispatcher(
            "test::user:command",
            {},
            UserCommandHandler,
        )
        assert dispatcher.__name__ == "Commands:test::user:command"
        assert dispatcher.__qualname__ == "Commands:test::user:command"

    def test_new_dispatcher_stores_its_stream_and_map_and_has_resolved_nothing(
        self, test_domain
    ):
        handler_map = {Register.__type__: UserCommandHandler}
        dispatcher = CommandDispatcher(
            "test::user:command", handler_map, UserCommandHandler
        )
        assert dispatcher._stream_category == "test::user:command"
        assert dispatcher._handler_map is handler_map
        assert dispatcher._last_resolved_handler is None
        assert dispatcher._last_resolved_item is None

    def test_module_is_engine(self, test_domain):
        dispatcher = CommandDispatcher(
            "test::user:command",
            {},
            UserCommandHandler,
        )
        assert dispatcher.__module__ == "protean.server.engine"

    def test_meta_copied_from_source_handler(self, test_domain):
        dispatcher = CommandDispatcher(
            "test::user:command",
            {},
            UserCommandHandler,
        )
        assert dispatcher.meta_ is UserCommandHandler.meta_


class TestCommandDispatcherRouting:
    def test_routes_register_command_to_correct_handler(self, test_domain):
        identifier = str(uuid4())
        command = Register(user_id=identifier, email="test@example.com")
        enriched = test_domain._enrich_command(command, True)
        message = Message.from_domain_object(enriched)

        engine = Engine(domain=test_domain, test_mode=True)

        subscription_key = "commands:test::user:command"
        subscription = engine._subscriptions[subscription_key]
        dispatcher = subscription.handler

        assert isinstance(dispatcher, CommandDispatcher)
        dispatcher._handle(message)
        assert len(register_calls) == 1

    def test_routes_activate_command_to_correct_handler(self, test_domain):
        identifier = str(uuid4())
        command = Activate(user_id=identifier)
        enriched = test_domain._enrich_command(command, True)
        message = Message.from_domain_object(enriched)

        engine = Engine(domain=test_domain, test_mode=True)

        subscription_key = "commands:test::user:command"
        dispatcher = engine._subscriptions[subscription_key].handler

        result = dispatcher._handle(message)
        assert len(activate_calls) == 1
        assert result == f"activated:{identifier}"
        assert dispatcher._last_resolved_handler is UserCommandHandler

    def test_routes_a_command_object_passed_without_a_message(self, test_domain):
        identifier = str(uuid4())
        command = test_domain._enrich_command(
            Register(user_id=identifier, email="test@example.com"), True
        )
        engine = Engine(domain=test_domain, test_mode=True)
        dispatcher = engine._subscriptions["commands:test::user:command"].handler

        dispatcher._handle(command)
        assert len(register_calls) == 1
        assert register_calls[0] is command
        assert dispatcher.resolve_handler(command) is UserCommandHandler

    def test_unknown_command_returns_none_with_warning(self, test_domain, caplog):
        dispatcher = CommandDispatcher(
            "test::user:command",
            {},
            UserCommandHandler,
        )

        identifier = str(uuid4())
        command = Register(user_id=identifier, email="test@example.com")
        enriched = test_domain._enrich_command(command, True)
        message = Message.from_domain_object(enriched)

        result = dispatcher._handle(message)
        assert result is None
        assert dispatcher._last_resolved_handler is None
        assert "No command handler registered" in caplog.text


class TestCommandDispatcherResolveHandler:
    def test_resolve_handler_returns_none_for_unknown(self, test_domain):
        dispatcher = CommandDispatcher(
            "test::user:command",
            {},
            UserCommandHandler,
        )

        identifier = str(uuid4())
        command = Register(user_id=identifier, email="test@example.com")
        enriched = test_domain._enrich_command(command, True)
        message = Message.from_domain_object(enriched)

        resolved = dispatcher.resolve_handler(message)
        assert resolved is None


class TestCommandDispatcherErrorHandling:
    def test_handle_error_delegates_to_resolved_handler(self, test_domain):
        engine = Engine(domain=test_domain, test_mode=True)
        subscription_key = "commands:test::user:command"
        dispatcher = engine._subscriptions[subscription_key].handler

        # ``handle_error`` calls the handler that the last ``_handle`` call resolved.
        identifier = str(uuid4())
        command = Register(user_id=identifier, email="test@example.com")
        enriched = test_domain._enrich_command(command, True)
        message = Message.from_domain_object(enriched)
        dispatcher._handle(message)

        exc = Exception("test")
        dispatcher.handle_error(exc, message)
        assert handled_errors == [(exc, message)]

    def test_handle_error_noop_without_resolution(self, test_domain):
        dispatcher = CommandDispatcher(
            "test::user:command",
            {},
            UserCommandHandler,
        )
        dispatcher.handle_error(Exception("test"), None)
        assert handled_errors == []

    def test_handle_error_skips_a_handler_without_the_hook(self, test_domain):
        class HandlerWithoutHook:
            pass

        dispatcher = CommandDispatcher("test::user:command", {}, UserCommandHandler)
        dispatcher._last_resolved_handler = HandlerWithoutHook
        dispatcher.handle_error(Exception("test"), None)
        assert handled_errors == []


class TestCommandDispatcherCaching:
    def test_resolve_then_handle_does_not_double_deserialize(self, test_domain):
        engine = Engine(domain=test_domain, test_mode=True)
        subscription_key = "commands:test::user:command"
        dispatcher = engine._subscriptions[subscription_key].handler

        identifier = str(uuid4())
        command = Register(user_id=identifier, email="test@example.com")
        enriched = test_domain._enrich_command(command, True)
        message = Message.from_domain_object(enriched)

        # ``Engine.handle_message`` calls ``resolve_handler`` before ``_handle``.
        resolved = dispatcher.resolve_handler(message)
        assert resolved is UserCommandHandler
        cached = dispatcher._last_resolved_item
        assert isinstance(cached, Register)
        assert cached.user_id == identifier

        dispatcher._handle(message)
        assert dispatcher._last_resolved_item is None
        assert len(register_calls) == 1
        assert register_calls[0] is cached


class TestEngineGroupsCommandsByStream:
    def test_one_subscription_per_stream_category(self, test_domain):
        engine = Engine(domain=test_domain, test_mode=True)

        # ``UserCommandHandler`` and ``FailingCommandHandler`` are both part of ``User``,
        # so they share one stream category.
        command_subscriptions = [
            key for key in engine._subscriptions if key.startswith("commands:")
        ]
        assert len(command_subscriptions) == 1
        assert command_subscriptions[0] == "commands:test::user:command"
