"""A command handler called from a ``@use_case`` does not retry a version conflict.

The handler runs inside the use case's UnitOfWork, so it does not retry in place.
The use case has no retry of its own, so its caller receives the conflict.
"""

import contextlib
from unittest.mock import patch

import pytest

from protean import Aggregate, ApplicationService, Command, CommandHandler
from protean.core.application_service import use_case
from protean.exceptions import ExpectedVersionError
from protean.fields import Identifier, String
from protean.utils.globals import current_domain
from protean.utils.mixins import handle


class Account(Aggregate):
    name: String(max_length=50)


class WriteAccount(Command, part_of=Account):
    account_id: Identifier(required=True)


inner_runs = 0


class AccountHandlers(CommandHandler, part_of=Account):
    @handle(WriteAccount)
    def write(self, command: WriteAccount) -> None:
        global inner_runs
        inner_runs += 1
        if inner_runs == 1:
            raise ExpectedVersionError("stale")
        current_domain.repository_for(Account).add(
            Account(id=command.account_id, name="written")
        )


class AccountService(ApplicationService, part_of=Account):
    @use_case
    def write(self, account_id: str) -> None:
        current_domain.process(WriteAccount(account_id=account_id), asynchronous=False)

    @use_case
    def write_ignoring_conflict(self, account_id: str) -> None:
        with contextlib.suppress(ExpectedVersionError):
            current_domain.process(
                WriteAccount(account_id=account_id), asynchronous=False
            )


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    global inner_runs
    inner_runs = 0
    test_domain.register(Account)
    test_domain.register(WriteAccount)
    test_domain.register(AccountHandlers)
    test_domain.register(AccountService)
    test_domain.init(traverse=False)


@patch("protean.utils.mixins.time.sleep")
def test_use_case_caller_receives_the_nested_handlers_conflict(mock_sleep, test_domain):
    with pytest.raises(ExpectedVersionError):
        AccountService().write("a1")

    assert inner_runs == 1
    assert test_domain.repository_for(Account).get_or_none("a1") is None
    mock_sleep.assert_not_called()


@patch("protean.utils.mixins.time.sleep")
def test_use_case_that_catches_the_nested_conflict_still_receives_it_at_commit(
    mock_sleep, test_domain
):
    with pytest.raises(ExpectedVersionError, match="stale"):
        AccountService().write_ignoring_conflict("a1")

    assert inner_runs == 1
    assert test_domain.repository_for(Account).get_or_none("a1") is None
    mock_sleep.assert_not_called()
