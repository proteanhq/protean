import logging
from typing import get_type_hints
from unittest.mock import MagicMock

import pytest

from protean import Aggregate, Command, CommandHandler
from protean.fields import Identifier
from protean.server.engine import CommandDispatcher
from protean.utils.eventing import Message
from protean.utils.mixins import handle


class Account(Aggregate):
    id: Identifier(identifier=True)


class OpenAccount(Command, part_of=Account):
    account_id: Identifier()


class AccountCommandHandler(CommandHandler, part_of=Account):
    @handle(OpenAccount)
    def open(self, command: OpenAccount) -> None:
        pass


@pytest.mark.parametrize(
    "method, annotated",
    [
        (
            "__init__",
            {"stream_category", "handler_map", "source_handler_cls", "return"},
        ),
        ("_to_domain_object", {"return"}),
        ("resolve_handler", {"message", "return"}),
        ("_handle", {"message", "return"}),
        ("handle_error", {"return"}),
    ],
)
def test_command_dispatcher_methods_are_annotated(method, annotated):
    hints = get_type_hints(getattr(CommandDispatcher, method))
    assert annotated <= set(hints)
    if method == "__init__":
        assert hints["return"] is type(None)


class TestCommandDispatcherNullSafety:
    """Use a mock Message, because a real one never deserializes to None."""

    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Account)
        test_domain.register(OpenAccount)
        test_domain.register(AccountCommandHandler)
        test_domain.init(traverse=False)

    def _make_dispatcher(self):
        return CommandDispatcher("test::stream", {}, AccountCommandHandler)

    def _message_that_deserializes_to_none(self):
        message = MagicMock(spec=Message)
        message.to_domain_object.return_value = None
        return message

    @pytest.mark.parametrize("method", ["resolve_handler", "_handle"])
    def test_returns_none_and_warns_on_deserialization_failure(self, method, caplog):
        """Neither method raises AttributeError when deserialization returns None."""
        dispatcher = self._make_dispatcher()

        with caplog.at_level(logging.WARNING):
            result = getattr(dispatcher, method)(
                self._message_that_deserializes_to_none()
            )

        assert result is None
        assert "Failed to deserialize message in stream 'test::stream'" in caplog.text
