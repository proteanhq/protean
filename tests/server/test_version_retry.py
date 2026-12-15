# The ``@handle`` wrapper retries a handler on ExpectedVersionError with
# exponential backoff. The wrapper raises the error to the subscription retry and
# DLQ pipeline only after the retries run out.

import contextlib
import logging
import warnings
from enum import Enum
from unittest.mock import patch
from uuid import uuid4

import pytest

from protean import Aggregate, Command, CommandHandler, Event, EventHandler
from protean.core.aggregate import apply
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import (
    ConfigurationError,
    ExpectedVersionError,
    TransactionError,
)
from protean.fields import Identifier, String
from protean.utils import mixins
from protean.utils.globals import current_domain, current_uow
from protean.utils.mixins import (
    _VERSION_RETRY_DEFAULTS,
    _get_version_retry_config,
    handle,
)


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

    @classmethod
    def register(cls, user_id: str, name: str, email: str) -> "User":
        user = cls(user_id=user_id, name=name, email=email)
        user.raise_(UserRegistered(user_id=user_id, name=name, email=email))
        return user

    def activate(self) -> None:
        self.raise_(UserActivated(user_id=self.user_id))

    def change_name(self, name: str) -> None:
        self.raise_(UserRenamed(user_id=self.user_id, name=name))

    @apply
    def registered(self, event: UserRegistered) -> None:
        self.user_id = event.user_id
        self.name = event.name
        self.email = event.email
        self.status = UserStatus.INACTIVE.value

    @apply
    def activated(self, _: UserActivated) -> None:
        self.status = UserStatus.ACTIVE.value

    @apply
    def renamed(self, event: UserRenamed) -> None:
        self.name = event.name


class RenameUser(Command, part_of=User):
    user_id: Identifier(required=True)
    name: String(required=True, max_length=50)


class UserCommandHandler(CommandHandler, part_of=User):
    @handle(RenameUser)
    def rename(self, command: RenameUser) -> None:
        repo = current_domain.repository_for(User)
        user = repo.get(command.user_id)
        user.change_name(command.name)
        repo.add(user)


class UserEventHandler(EventHandler, part_of=User):
    @handle(UserRegistered)
    def on_registered(self, event: UserRegistered) -> None:
        pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(UserRegistered)
    test_domain.register(UserActivated)
    test_domain.register(UserRenamed)
    test_domain.register(RenameUser)
    # Tests that register their own `RenameUser` handler would collide with
    # `UserCommandHandler`. The one test that needs `UserCommandHandler`
    # registers it.
    test_domain.register(UserEventHandler)
    test_domain.init(traverse=False)


def _create_user(test_domain) -> str:
    identifier = str(uuid4())
    with UnitOfWork():
        repo = test_domain.repository_for(User)
        user = User.register(user_id=identifier, name="John", email="john@example.com")
        repo.add(user)
    return identifier


class TestVersionRetryDefaults:
    def test_default_values(self):
        assert _VERSION_RETRY_DEFAULTS["enabled"] is True
        assert _VERSION_RETRY_DEFAULTS["max_retries"] == 3
        assert _VERSION_RETRY_DEFAULTS["base_delay_seconds"] == 0.05
        assert _VERSION_RETRY_DEFAULTS["max_delay_seconds"] == 1.0

    @pytest.mark.parametrize(
        "overrides",
        [
            None,
            {
                "enabled": False,
                "max_retries": 5,
                "base_delay_seconds": 0.1,
                "max_delay_seconds": 2.0,
            },
            {"max_retries": 10},
        ],
        ids=["domain-defaults", "all-keys", "one-key"],
    )
    def test_config_read_from_active_domain(self, test_domain, caplog, overrides):
        if overrides is not None:
            test_domain.config["server"]["version_retry"] = overrides
        caplog.set_level(logging.WARNING, logger="protean.utils.mixins")

        config = _get_version_retry_config()

        assert config == {**_VERSION_RETRY_DEFAULTS, **(overrides or {})}
        assert [r for r in caplog.records if r.name == "protean.utils.mixins"] == []

    @pytest.fixture
    def fresh_warnings(self, monkeypatch):
        """Forget the ``[server]`` tables earlier tests already warned about."""
        monkeypatch.setattr(mixins, "_warned_version_retry_configs", set())

    @pytest.mark.parametrize(
        "bad_config",
        [
            {"max_retries": "three"},
            {"base_delay_seconds": None},
            # TOML accepts ``inf``, and ``int(inf)`` raises OverflowError.
            {"max_retries": float("inf")},
            "not-a-table",
        ],
    )
    def test_invalid_config_falls_back_to_defaults_with_warning(
        self, test_domain, caplog, fresh_warnings, bad_config
    ):
        test_domain.config["server"]["version_retry"] = bad_config
        caplog.set_level(logging.WARNING, logger="protean.utils.mixins")

        config = _get_version_retry_config()

        assert config == _VERSION_RETRY_DEFAULTS
        records = [r for r in caplog.records if r.name == "protean.utils.mixins"]
        assert len(records) == 1
        assert records[0].levelno == logging.WARNING
        message = records[0].getMessage()
        assert message.startswith("Invalid `server.version_retry` configuration (")
        assert message.endswith("); using the defaults")
        if isinstance(bad_config, dict):
            assert f"version_retry = {bad_config!r}" in message
        else:
            assert "`server.version_retry` is a str, not a table" in message
        # A conversion failure carries its traceback, and a non-table has none.
        assert bool(records[0].exc_info) == isinstance(bad_config, dict)

    def test_warning_leaves_the_rest_of_the_server_table_out(
        self, test_domain, caplog, fresh_warnings
    ):
        # An operator can store credentials in other `[server]` keys.
        test_domain.config["server"]["admin_token"] = "s3cr3t-token"
        test_domain.config["server"]["version_retry"] = {"max_retries": "three"}
        caplog.set_level(logging.WARNING, logger="protean.utils.mixins")

        assert _get_version_retry_config() == _VERSION_RETRY_DEFAULTS

        records = [r for r in caplog.records if r.name == "protean.utils.mixins"]
        assert len(records) == 1
        assert "s3cr3t-token" not in records[0].getMessage()
        assert "s3cr3t-token" not in caplog.text

    def test_invalid_config_warns_once(self, test_domain, caplog, fresh_warnings):
        # Each handler call reads the config again.
        test_domain.config["server"]["version_retry"] = {"max_retries": "three"}
        caplog.set_level(logging.WARNING, logger="protean.utils.mixins")

        for _ in range(3):
            assert _get_version_retry_config() == _VERSION_RETRY_DEFAULTS

        records = [r for r in caplog.records if r.name == "protean.utils.mixins"]
        assert len(records) == 1

    @pytest.mark.parametrize("error", [RuntimeError, AttributeError, TypeError])
    def test_unexpected_config_error_propagates(self, test_domain, error):
        class BrokenTable(dict):
            def get(self, *args, **kwargs):
                raise error("config error")

        test_domain.config["server"] = BrokenTable()

        # Only a conversion error or a non-table value falls back to the defaults.
        with pytest.raises(error, match="config error"):
            _get_version_retry_config()

    def test_non_table_server_section_falls_back_with_warning(
        self, test_domain, caplog, fresh_warnings
    ):
        test_domain.config["server"] = "redis://user:s3cr3t@host"
        caplog.set_level(logging.WARNING, logger="protean.utils.mixins")

        assert _get_version_retry_config() == _VERSION_RETRY_DEFAULTS

        records = [r for r in caplog.records if r.name == "protean.utils.mixins"]
        assert len(records) == 1
        message = records[0].getMessage()
        assert "`server` is a str, not a table" in message
        assert "s3cr3t" not in message

    def test_config_falls_back_when_no_domain_active(self, test_domain):
        from protean.utils.globals import _domain_context_stack

        ctx = _domain_context_stack.pop()
        try:
            # The read raises no "outside of domain context" warning either.
            with warnings.catch_warnings():
                warnings.simplefilter("error")
                config = _get_version_retry_config()
            assert config == _VERSION_RETRY_DEFAULTS
        finally:
            _domain_context_stack.push(ctx)

    def test_domain_config_has_version_retry_section(self, test_domain):
        server_config = test_domain.config.get("server", {})
        vr = server_config.get("version_retry", {})
        assert "enabled" in vr
        assert "max_retries" in vr
        assert "base_delay_seconds" in vr
        assert "max_delay_seconds" in vr


class ConflictHandler(CommandHandler, part_of=User):
    conflicts = 0
    attempt_count = 0
    seen_uows: list = []

    @handle(RenameUser)
    def rename(self, command: RenameUser) -> str:
        ConflictHandler.attempt_count += 1
        ConflictHandler.seen_uows.append(current_uow._get_current_object())
        if ConflictHandler.attempt_count <= ConflictHandler.conflicts:
            raise ExpectedVersionError(
                "Wrong expected version: 0 (Stream: test, Stream Version: 1)"
            )
        repo = current_domain.repository_for(User)
        user = repo.get(command.user_id)
        user.change_name(command.name)
        repo.add(user)
        return "renamed"


class BadHandler(CommandHandler, part_of=User):
    errors: list = []
    attempt_count = 0

    @handle(RenameUser)
    def rename(self, command: RenameUser) -> None:
        BadHandler.attempt_count += 1
        raise BadHandler.errors[BadHandler.attempt_count - 1]


class TestRetryOnVersionError:
    @patch("protean.utils.mixins.time.sleep")
    def test_succeeds_on_first_attempt(self, mock_sleep, test_domain, caplog):
        test_domain.register(UserCommandHandler)
        test_domain.init(traverse=False)

        identifier = _create_user(test_domain)

        command = RenameUser(user_id=identifier, name="Jane")
        enriched = test_domain._enrich_command(command, True)
        with caplog.at_level(logging.DEBUG, logger="protean.utils.mixins"):
            UserCommandHandler._handle(enriched)

        repo = test_domain.repository_for(User)
        user = repo.get(identifier)
        assert user.name == "Jane"
        mock_sleep.assert_not_called()
        assert [r for r in caplog.records if "Version conflict" in r.message] == []

    @pytest.mark.parametrize("conflicts", [1, 2])
    @patch("protean.utils.mixins.time.sleep")
    def test_retries_on_version_error_then_succeeds(
        self, mock_sleep, test_domain, caplog, conflicts
    ):
        ConflictHandler.conflicts = conflicts
        ConflictHandler.attempt_count = 0
        ConflictHandler.seen_uows = []

        test_domain.register(ConflictHandler)
        test_domain.init(traverse=False)

        identifier = _create_user(test_domain)

        command = RenameUser(user_id=identifier, name="Jane")
        enriched = test_domain._enrich_command(command, True)
        with caplog.at_level(logging.DEBUG, logger="protean.utils.mixins"):
            result = ConflictHandler._handle(enriched)

        assert result == "renamed"
        assert ConflictHandler.attempt_count == conflicts + 1
        assert len({id(uow) for uow in ConflictHandler.seen_uows}) == conflicts + 1
        assert mock_sleep.call_count == conflicts
        retry_logs = [r for r in caplog.records if "Version conflict" in r.message]
        assert len(retry_logs) == conflicts
        for number, record in enumerate(retry_logs, start=1):
            assert f"retrying ({number}/3)" in record.message
        assert test_domain.repository_for(User).get(identifier).name == "Jane"

    @pytest.mark.parametrize(
        "errors",
        [
            [ValueError("business rule violation")],
            [
                ExpectedVersionError("conflict"),
                RuntimeError("unexpected error on retry"),
            ],
        ],
        ids=["first-attempt", "after-a-version-conflict"],
    )
    @patch("protean.utils.mixins.time.sleep")
    def test_other_error_propagates_without_retry(
        self, mock_sleep, test_domain, errors
    ):
        BadHandler.errors = errors
        BadHandler.attempt_count = 0

        test_domain.register(BadHandler)
        test_domain.init(traverse=False)

        identifier = _create_user(test_domain)

        command = RenameUser(user_id=identifier, name="Jane")
        enriched = test_domain._enrich_command(command, True)

        with pytest.raises(type(errors[-1]), match=str(errors[-1])):
            BadHandler._handle(enriched)

        assert BadHandler.attempt_count == len(errors)


class FailHandler(CommandHandler, part_of=User):
    attempt_count = 0

    @handle(RenameUser)
    def rename(self, command: RenameUser) -> None:
        FailHandler.attempt_count += 1
        raise ExpectedVersionError("conflict")


class TestRetryDisabled:
    @pytest.mark.parametrize(
        "key, value",
        [("enabled", False), ("max_retries", 0)],
        ids=["enabled-flag", "zero-retries"],
    )
    @patch("protean.utils.mixins.time.sleep")
    def test_disabled_retry_raises_on_first_conflict(
        self, mock_sleep, test_domain, key, value
    ):
        FailHandler.attempt_count = 0

        test_domain.register(FailHandler)
        test_domain.init(traverse=False)

        # Set after ``init``, so that ``init`` cannot reset the value.
        test_domain.config["server"]["version_retry"][key] = value

        identifier = _create_user(test_domain)

        command = RenameUser(user_id=identifier, name="Jane")
        enriched = test_domain._enrich_command(command, True)

        with pytest.raises(ExpectedVersionError):
            FailHandler._handle(enriched)

        assert FailHandler.attempt_count == 1
        mock_sleep.assert_not_called()


class PersistentlyFailingHandler(CommandHandler, part_of=User):
    attempt_count = 0

    @handle(RenameUser)
    def rename(self, command: RenameUser) -> None:
        PersistentlyFailingHandler.attempt_count += 1
        raise ExpectedVersionError("persistent version conflict")


class TestExponentialBackoff:
    @pytest.mark.parametrize(
        "overrides, delays",
        [
            # The defaults allow 3 retries: 4 attempts and 3 sleeps.
            ({}, [0.05, 0.1, 0.2]),
            ({"max_retries": 1}, [0.05]),
            (
                {
                    "max_retries": 4,
                    "base_delay_seconds": 0.1,
                    "max_delay_seconds": 10.0,
                },
                [0.1, 0.2, 0.4, 0.8],
            ),
            (
                {"max_retries": 5, "base_delay_seconds": 0.5, "max_delay_seconds": 1.0},
                [0.5, 1.0, 1.0, 1.0, 1.0],
            ),
        ],
        ids=["defaults", "one-retry", "exponential", "capped-at-max"],
    )
    @patch("protean.utils.mixins.time.sleep")
    def test_exhausted_retries_raise_after_backoff_delays(
        self, mock_sleep, test_domain, overrides, delays
    ):
        # Each delay is ``base_delay_seconds * 2**attempt``, capped at
        # ``max_delay_seconds``.
        PersistentlyFailingHandler.attempt_count = 0

        test_domain.register(PersistentlyFailingHandler)
        test_domain.init(traverse=False)

        # Set after ``init``, so that ``init`` cannot reset the values.
        test_domain.config["server"]["version_retry"].update(overrides)

        identifier = _create_user(test_domain)

        command = RenameUser(user_id=identifier, name="Jane")
        enriched = test_domain._enrich_command(command, True)

        with pytest.raises(ExpectedVersionError, match="persistent version conflict"):
            PersistentlyFailingHandler._handle(enriched)

        assert PersistentlyFailingHandler.attempt_count == len(delays) + 1
        assert [call.args[0] for call in mock_sleep.call_args_list] == pytest.approx(
            delays
        )


class RetryEventHandler(EventHandler, part_of=User):
    attempt_count = 0

    @handle(UserRegistered)
    def on_registered(self, event: UserRegistered) -> None:
        RetryEventHandler.attempt_count += 1
        if RetryEventHandler.attempt_count == 1:
            raise ExpectedVersionError("concurrent modification")


class TestEventHandlerRetry:
    @patch("protean.utils.mixins.time.sleep")
    def test_event_handler_retries_on_version_error(self, mock_sleep, test_domain):
        RetryEventHandler.attempt_count = 0

        test_domain.register(RetryEventHandler)
        test_domain.init(traverse=False)

        event = UserRegistered(
            user_id=str(uuid4()), name="John", email="john@example.com"
        )
        RetryEventHandler._handle(event)

        assert RetryEventHandler.attempt_count == 2
        mock_sleep.assert_called_once()


@pytest.fixture(params=[False, True], ids=["outbox-off", "outbox-on"])
def outbox(request, test_domain):
    if request.param:
        test_domain.config["enable_outbox"] = True
        test_domain.config["server"]["default_subscription_type"] = "stream"
        test_domain.init(traverse=False)
    return request.param


class CountingRegisteringHandler(CommandHandler, part_of=User):
    attempt_count = 0

    @handle(RenameUser)
    def rename(self, command: RenameUser) -> None:
        CountingRegisteringHandler.attempt_count += 1
        user = User.register(
            user_id=command.user_id, name=command.name, email="j@example.com"
        )
        current_domain.repository_for(User).add(user)


class StaleHandler(CommandHandler, part_of=User):
    attempt_count = 0
    stale = None

    @handle(RenameUser)
    def rename(self, command: RenameUser) -> None:
        StaleHandler.attempt_count += 1
        repo = current_domain.repository_for(User)
        # The first attempt writes the copy loaded before the winner
        # committed, so its append hits a real version conflict.
        if StaleHandler.attempt_count == 1:
            assert StaleHandler.stale is not None
            user = StaleHandler.stale
        else:
            user = repo.get(command.user_id)
        user.change_name(command.name)
        repo.add(user)


class TestCommitFailureRetry:
    """Only a version conflict at commit is retried.

    Any other failure at commit surfaces after one run of the handler.
    """

    @patch("protean.utils.mixins.time.sleep")
    def test_value_error_at_commit_is_not_retried(
        self, mock_sleep, test_domain, outbox
    ):
        CountingRegisteringHandler.attempt_count = 0

        test_domain.register(CountingRegisteringHandler)
        test_domain.init(traverse=False)
        assert test_domain.has_outbox is outbox

        command = RenameUser(user_id=str(uuid4()), name="Jane")
        enriched = test_domain._enrich_command(command, True)
        with patch.object(
            test_domain.event_store, "append", side_effect=ValueError("boom")
        ):
            with pytest.raises(TransactionError) as exc_info:
                CountingRegisteringHandler._handle(enriched)

        assert exc_info.value.extra_info["original_exception"] == "ValueError"
        assert exc_info.value.extra_info["original_message"] == "boom"
        assert isinstance(exc_info.value.__cause__, ValueError)
        assert CountingRegisteringHandler.attempt_count == 1
        mock_sleep.assert_not_called()

    @patch("protean.utils.mixins.time.sleep")
    def test_event_store_conflict_at_commit_is_retried(
        self, mock_sleep, test_domain, outbox, caplog
    ):
        StaleHandler.attempt_count = 0
        StaleHandler.stale = None

        test_domain.register(StaleHandler)
        test_domain.init(traverse=False)
        assert test_domain.has_outbox is outbox

        identifier = _create_user(test_domain)
        StaleHandler.stale = test_domain.repository_for(User).get(identifier)
        with UnitOfWork():
            winner = test_domain.repository_for(User).get(identifier)
            winner.change_name("Winner")
            test_domain.repository_for(User).add(winner)

        command = RenameUser(user_id=identifier, name="Jane")
        enriched = test_domain._enrich_command(command, True)
        with caplog.at_level(logging.ERROR, logger="protean.core.unit_of_work"):
            StaleHandler._handle(enriched)

        assert StaleHandler.attempt_count == 2
        mock_sleep.assert_called_once()
        failed = [r for r in caplog.records if r.getMessage() == "uow.commit_failed"]
        assert len(failed) == 1
        assert failed[0].exc_info is not None
        assert failed[0].exc_info[0] is ExpectedVersionError
        assert test_domain.repository_for(User).get(identifier).name == "Jane"


class ConflictingReaction(EventHandler, part_of=User):
    runs = 0

    @handle(UserRegistered)
    def on_registered(self, event: UserRegistered) -> None:
        ConflictingReaction.runs += 1
        raise ExpectedVersionError("reaction conflicted")


class RecordingReaction(EventHandler, part_of=User):
    ran: list[str] = []

    @handle(UserRegistered)
    def on_registered(self, event: UserRegistered) -> None:
        RecordingReaction.ran.append(event.user_id)


class FailingReaction(EventHandler, part_of=User):
    error: Exception = ValueError("reaction failed")

    @handle(UserRegistered)
    def on_registered(self, event: UserRegistered) -> None:
        raise FailingReaction.error


class RenamingReaction(EventHandler, part_of=User):
    attempts = 0
    stale = None

    @handle(UserRegistered)
    def on_registered(self, event: UserRegistered) -> None:
        stale = RenamingReaction.stale
        if stale is None or event.user_id == stale.user_id:
            return  # Ignore the setup's registration of the other user.
        RenamingReaction.attempts += 1
        repo = current_domain.repository_for(User)
        # The first attempt writes a copy loaded before another write
        # committed, so its own commit hits a real version conflict.
        if RenamingReaction.attempts == 1:
            other = stale
        else:
            other = repo.get(stale.user_id)
        other.change_name("Reacted")
        repo.add(other)


class TestSyncEventHandlerConflict:
    """A version conflict raised by a sync event handler does not rerun the command.

    Under sync processing the event handlers run inside the command's commit,
    after its writes are saved. Rerunning the command would save them again.
    """

    @staticmethod
    def _registering_handler(runs: list[str]) -> type[CommandHandler]:
        class RegisteringHandler(CommandHandler, part_of=User):
            @handle(RenameUser)
            def rename(self, command: RenameUser) -> None:
                runs.append(command.user_id)
                user = User.register(
                    user_id=command.user_id, name=command.name, email="j@example.com"
                )
                current_domain.repository_for(User).add(user)

        return RegisteringHandler

    @staticmethod
    def _stored_types(test_domain, user_id: str) -> list[str]:
        messages = test_domain.event_store.read(f"test::user-{user_id}")
        return [m.metadata.headers.type for m in messages]

    @patch("protean.utils.mixins.time.sleep")
    def test_conflict_from_sync_event_handler_is_not_retried(
        self, mock_sleep, test_domain, caplog
    ):
        runs: list[str] = []
        ConflictingReaction.runs = 0
        RegisteringHandler = self._registering_handler(runs)

        test_domain.register(RegisteringHandler)
        test_domain.register(ConflictingReaction)
        test_domain.init(traverse=False)
        assert test_domain.config["event_processing"] == "sync"

        user_id = str(uuid4())
        enriched = test_domain._enrich_command(
            RenameUser(user_id=user_id, name="Jane"), True
        )
        with (
            caplog.at_level(logging.ERROR, logger="protean.core.unit_of_work"),
            pytest.raises(TransactionError) as exc_info,
        ):
            RegisteringHandler._handle(enriched)

        cause = exc_info.value.__cause__
        assert isinstance(cause, ExpectedVersionError)
        assert str(cause) == "reaction conflicted"
        failed = [r for r in caplog.records if r.getMessage() == "uow.commit_failed"]
        assert len(failed) == 1
        assert failed[0].exc_info is not None
        assert failed[0].exc_info[0] is ExpectedVersionError
        assert exc_info.value.extra_info["original_exception"] == (
            "ExpectedVersionError"
        )
        assert runs == [user_id]
        # The reaction's own @handle wrapper retried it, and the command ran once.
        assert ConflictingReaction.runs == 1 + _VERSION_RETRY_DEFAULTS["max_retries"]
        assert self._stored_types(test_domain, user_id) == ["Test.UserRegistered.v1"]
        assert test_domain.repository_for(User).get(user_id).name == "Jane"

    @patch("protean.utils.mixins.time.sleep")
    def test_conflict_from_sync_event_handler_through_process(
        self, mock_sleep, test_domain
    ):
        runs: list[str] = []
        RegisteringHandler = self._registering_handler(runs)

        test_domain.register(RegisteringHandler)
        test_domain.register(ConflictingReaction)
        test_domain.init(traverse=False)

        user_id = str(uuid4())
        with pytest.raises(TransactionError) as exc_info:
            test_domain.process(
                RenameUser(user_id=user_id, name="Jane"), asynchronous=False
            )

        assert isinstance(exc_info.value.__cause__, ExpectedVersionError)
        assert runs == [user_id]
        assert self._stored_types(test_domain, user_id) == ["Test.UserRegistered.v1"]

    @patch("protean.utils.mixins.time.sleep")
    def test_other_handler_classes_run_after_a_conflict(self, mock_sleep, test_domain):
        runs: list[str] = []
        RecordingReaction.ran = []
        RegisteringHandler = self._registering_handler(runs)

        test_domain.register(RegisteringHandler)
        test_domain.register(ConflictingReaction)
        test_domain.register(RecordingReaction)
        test_domain.init(traverse=False)

        user_id = str(uuid4())
        enriched = test_domain._enrich_command(
            RenameUser(user_id=user_id, name="Jane"), True
        )
        with pytest.raises(TransactionError) as exc_info:
            RegisteringHandler._handle(enriched)

        assert isinstance(exc_info.value.__cause__, ExpectedVersionError)
        assert RecordingReaction.ran == [user_id]
        assert runs == [user_id]

    @patch("protean.utils.mixins.time.sleep")
    def test_conflict_and_another_failure_are_grouped(self, mock_sleep, test_domain):
        runs: list[str] = []
        FailingReaction.error = ValueError("reaction failed")
        RegisteringHandler = self._registering_handler(runs)

        test_domain.register(RegisteringHandler)
        test_domain.register(ConflictingReaction)
        test_domain.register(FailingReaction)
        test_domain.init(traverse=False)

        user_id = str(uuid4())
        enriched = test_domain._enrich_command(
            RenameUser(user_id=user_id, name="Jane"), True
        )
        with pytest.raises(TransactionError) as exc_info:
            RegisteringHandler._handle(enriched)

        cause = exc_info.value.__cause__
        assert isinstance(cause, ExceptionGroup)
        assert sorted(type(e).__name__ for e in cause.exceptions) == [
            "ExpectedVersionError",
            "ValueError",
        ]
        assert runs == [user_id]

    @pytest.mark.parametrize(
        "make_error",
        [
            # Named like SQLAlchemy's, which only ``SADatabase.flush`` and
            # ``commit`` translate to a version conflict, so a reaction's
            # error of that name is wrapped like any other.
            lambda: type("StaleDataError", (Exception,), {})("stale in reaction"),
            lambda: ConfigurationError("reaction misconfigured"),
            # Under sync processing the event handler runs inside the commit,
            # after the events are durable. Retrying would append them again.
            lambda: ValueError("reaction failed"),
        ],
        ids=["stale-data-error", "configuration-error", "value-error"],
    )
    def test_any_reaction_failure_is_wrapped_and_not_retried(
        self, test_domain, make_error
    ):
        runs: list[str] = []
        RegisteringHandler = self._registering_handler(runs)
        error = make_error()
        FailingReaction.error = error

        test_domain.register(RegisteringHandler)
        test_domain.register(FailingReaction)
        test_domain.init(traverse=False)

        user_id = str(uuid4())
        enriched = test_domain._enrich_command(
            RenameUser(user_id=user_id, name="Jane"), True
        )
        with pytest.raises(TransactionError) as exc_info:
            RegisteringHandler._handle(enriched)

        assert exc_info.value.__cause__ is error
        assert exc_info.value.extra_info["original_exception"] == (type(error).__name__)
        assert runs == [user_id]
        assert self._stored_types(test_domain, user_id) == ["Test.UserRegistered.v1"]

    def test_a_reaction_failure_with_a_broken_str_keeps_its_cause(self, test_domain):
        runs: list[str] = []
        RegisteringHandler = self._registering_handler(runs)

        class Unprintable(Exception):
            def __str__(self) -> str:
                raise RuntimeError("str is broken")

        error = Unprintable()
        FailingReaction.error = error

        test_domain.register(RegisteringHandler)
        test_domain.register(FailingReaction)
        test_domain.init(traverse=False)

        user_id = str(uuid4())
        enriched = test_domain._enrich_command(
            RenameUser(user_id=user_id, name="Jane"), True
        )
        with pytest.raises(TransactionError) as exc_info:
            RegisteringHandler._handle(enriched)

        assert exc_info.value.__cause__ is error
        assert exc_info.value.extra_info["original_exception"] == "Unprintable"
        assert exc_info.value.extra_info["original_message"] == "<unprintable>"
        assert runs == [user_id]

    @patch("protean.utils.mixins.time.sleep")
    def test_handler_own_write_conflict_is_retried_by_the_handler(
        self, mock_sleep, test_domain
    ):
        runs: list[str] = []
        RenamingReaction.attempts = 0
        RenamingReaction.stale = None
        RegisteringHandler = self._registering_handler(runs)

        test_domain.register(RegisteringHandler)
        test_domain.register(RenamingReaction)
        test_domain.init(traverse=False)

        other_id = _create_user(test_domain)
        RenamingReaction.stale = test_domain.repository_for(User).get(other_id)
        with UnitOfWork():
            winner = test_domain.repository_for(User).get(other_id)
            winner.change_name("Winner")
            test_domain.repository_for(User).add(winner)

        user_id = str(uuid4())
        enriched = test_domain._enrich_command(
            RenameUser(user_id=user_id, name="Jane"), True
        )
        RegisteringHandler._handle(enriched)

        assert runs == [user_id]
        assert RenamingReaction.attempts == 2
        assert test_domain.repository_for(User).get(other_id).name == "Reacted"
        assert self._stored_types(test_domain, user_id) == ["Test.UserRegistered.v1"]


class Account(Aggregate):
    name: String(max_length=50)


class OpenAccount(Command, part_of=Account):
    account_id: Identifier(required=True)


class WriteAccount(Command, part_of=Account):
    account_id: Identifier(required=True)


class AccountHandlersWithOneNestedConflict(CommandHandler, part_of=Account):
    runs = {"outer": 0, "inner": 0}

    @handle(OpenAccount)
    def open(self, command: OpenAccount) -> None:
        AccountHandlersWithOneNestedConflict.runs["outer"] += 1
        current_domain.process(
            WriteAccount(account_id=command.account_id), asynchronous=False
        )

    @handle(WriteAccount)
    def write(self, command: WriteAccount) -> None:
        AccountHandlersWithOneNestedConflict.runs["inner"] += 1
        if AccountHandlersWithOneNestedConflict.runs["inner"] == 1:
            raise ExpectedVersionError("stale")
        current_domain.repository_for(Account).add(
            Account(id=command.account_id, name="written")
        )


class ConflictingWriteHandler(CommandHandler, part_of=Account):
    runs = 0

    @handle(WriteAccount)
    def write(self, command: WriteAccount) -> None:
        ConflictingWriteHandler.runs += 1
        raise ExpectedVersionError("stale")


class AccountHandlersWithLastingNestedConflict(CommandHandler, part_of=Account):
    runs = {"outer": 0, "inner": 0}

    @handle(OpenAccount)
    def open(self, command: OpenAccount) -> None:
        AccountHandlersWithLastingNestedConflict.runs["outer"] += 1
        current_domain.process(
            WriteAccount(account_id=command.account_id), asynchronous=False
        )

    @handle(WriteAccount)
    def write(self, command: WriteAccount) -> None:
        AccountHandlersWithLastingNestedConflict.runs["inner"] += 1
        raise ExpectedVersionError("stale")


class AccountHandlersCatchingNestedConflict(CommandHandler, part_of=Account):
    runs = {"outer": 0, "inner": 0}

    @handle(OpenAccount)
    def open(self, command: OpenAccount) -> None:
        AccountHandlersCatchingNestedConflict.runs["outer"] += 1
        with contextlib.suppress(ExpectedVersionError):
            current_domain.process(
                WriteAccount(account_id=command.account_id),
                asynchronous=False,
            )

    @handle(WriteAccount)
    def write(self, command: WriteAccount) -> None:
        AccountHandlersCatchingNestedConflict.runs["inner"] += 1
        if AccountHandlersCatchingNestedConflict.runs["inner"] == 1:
            raise ExpectedVersionError("stale")
        current_domain.repository_for(Account).add(
            Account(id=command.account_id, name="written")
        )


class AccountHandlersCatchingNestedRuntimeError(CommandHandler, part_of=Account):
    outer_runs = 0
    error: Exception = RuntimeError("inner failed")

    @handle(OpenAccount)
    def open(self, command: OpenAccount) -> None:
        AccountHandlersCatchingNestedRuntimeError.outer_runs += 1
        current_domain.repository_for(Account).add(
            Account(id=command.account_id, name="outer")
        )
        with contextlib.suppress(RuntimeError):
            current_domain.process(
                WriteAccount(account_id=command.account_id),
                asynchronous=False,
            )

    @handle(WriteAccount)
    def write(self, command: WriteAccount) -> None:
        raise AccountHandlersCatchingNestedRuntimeError.error


class TestNestedHandlerRetry:
    """A handler that runs inside an active UnitOfWork does not retry in place.

    Its UnitOfWork joins the outer one, so a failed attempt has already marked
    the whole transaction rollback-only. The conflict propagates, and the
    outermost handler retries the whole chain in a fresh UnitOfWork.
    """

    @pytest.fixture(autouse=True)
    def register_accounts(self, test_domain):
        test_domain.register(Account)
        test_domain.register(OpenAccount)
        test_domain.register(WriteAccount)

    @patch("protean.utils.mixins.time.sleep")
    def test_conflict_in_nested_handler_is_retried_by_the_outer_handler(
        self, mock_sleep, test_domain
    ):
        AccountHandlersWithOneNestedConflict.runs = {"outer": 0, "inner": 0}

        test_domain.register(AccountHandlersWithOneNestedConflict)
        test_domain.init(traverse=False)

        test_domain.process(OpenAccount(account_id="a1"), asynchronous=False)

        assert AccountHandlersWithOneNestedConflict.runs["inner"] == 2
        assert AccountHandlersWithOneNestedConflict.runs["outer"] == 2
        account = test_domain.repository_for(Account).get_or_none("a1")
        assert account is not None
        assert account.name == "written"
        mock_sleep.assert_called_once()

    @patch("protean.utils.mixins.time.sleep")
    def test_handler_inside_an_open_unit_of_work_does_not_retry(
        self, mock_sleep, test_domain
    ):
        ConflictingWriteHandler.runs = 0

        test_domain.register(ConflictingWriteHandler)
        test_domain.init(traverse=False)

        with pytest.raises(ExpectedVersionError):
            with UnitOfWork():
                test_domain.process(WriteAccount(account_id="a1"), asynchronous=False)

        assert ConflictingWriteHandler.runs == 1
        mock_sleep.assert_not_called()

    @patch("protean.utils.mixins.time.sleep")
    def test_a_nested_conflict_that_never_clears_is_retried_only_by_the_outer_handler(
        self, mock_sleep, test_domain
    ):
        AccountHandlersWithLastingNestedConflict.runs = {"outer": 0, "inner": 0}

        test_domain.register(AccountHandlersWithLastingNestedConflict)
        test_domain.init(traverse=False)

        with pytest.raises(ExpectedVersionError):
            test_domain.process(OpenAccount(account_id="a1"), asynchronous=False)

        max_retries = _VERSION_RETRY_DEFAULTS["max_retries"]
        runs = AccountHandlersWithLastingNestedConflict.runs
        assert runs["outer"] == max_retries + 1
        assert runs["inner"] == max_retries + 1
        assert mock_sleep.call_count == max_retries

    @patch("protean.utils.mixins.time.sleep")
    def test_a_nested_conflict_the_outer_handler_catches_is_retried(
        self, mock_sleep, test_domain
    ):
        AccountHandlersCatchingNestedConflict.runs = {"outer": 0, "inner": 0}

        test_domain.register(AccountHandlersCatchingNestedConflict)
        test_domain.init(traverse=False)

        test_domain.process(OpenAccount(account_id="a1"), asynchronous=False)

        assert AccountHandlersCatchingNestedConflict.runs["outer"] == 2
        assert AccountHandlersCatchingNestedConflict.runs["inner"] == 2
        account = test_domain.repository_for(Account).get_or_none("a1")
        assert account is not None
        assert account.name == "written"
        mock_sleep.assert_called_once()

    def _register_catching_handlers(self, test_domain, inner_error, **options):
        runs = {"outer": 0, "inner": 0}

        class AccountHandlers(CommandHandler, part_of=Account, **options):
            @handle(OpenAccount)
            def open(self, command: OpenAccount) -> None:
                runs["outer"] += 1
                with contextlib.suppress(type(inner_error)):
                    current_domain.process(
                        WriteAccount(account_id=command.account_id),
                        asynchronous=False,
                    )

            @handle(WriteAccount)
            def write(self, command: WriteAccount) -> None:
                runs["inner"] += 1
                if runs["inner"] == 1:
                    raise inner_error
                current_domain.repository_for(Account).add(
                    Account(id=command.account_id, name="written")
                )

        test_domain.register(AccountHandlers)
        test_domain.init(traverse=False)
        return runs

    @patch("protean.utils.mixins.time.sleep")
    def test_a_caught_nested_error_in_retry_exceptions_is_retried(
        self, mock_sleep, test_domain
    ):
        runs = self._register_catching_handlers(
            test_domain,
            ConnectionError("lost"),
            retries=2,
            retry_exceptions=[ConnectionError],
        )

        test_domain.process(OpenAccount(account_id="a1"), asynchronous=False)

        assert runs == {"outer": 2, "inner": 2}
        account = test_domain.repository_for(Account).get_or_none("a1")
        assert account is not None
        assert account.name == "written"
        mock_sleep.assert_called_once()

    @patch("protean.utils.mixins.time.sleep")
    def test_a_caught_nested_error_in_server_transient_retry_is_retried(
        self, mock_sleep, test_domain
    ):
        test_domain.config["server"]["transient_retry"].update(
            {
                "enabled": True,
                "max_retries": 2,
                "exceptions": ["builtins.TimeoutError"],
            }
        )
        runs = self._register_catching_handlers(test_domain, TimeoutError("slow"))

        test_domain.process(OpenAccount(account_id="a1"), asynchronous=False)

        assert runs == {"outer": 2, "inner": 2}
        account = test_domain.repository_for(Account).get_or_none("a1")
        assert account is not None
        assert account.name == "written"
        mock_sleep.assert_called_once()

    @patch("protean.utils.mixins.time.sleep")
    def test_a_caught_nested_error_outside_the_retry_policy_propagates(
        self, mock_sleep, test_domain
    ):
        err = RuntimeError("inner failed")
        AccountHandlersCatchingNestedRuntimeError.outer_runs = 0
        AccountHandlersCatchingNestedRuntimeError.error = err

        test_domain.register(AccountHandlersCatchingNestedRuntimeError)
        test_domain.init(traverse=False)

        with pytest.raises(RuntimeError) as excinfo:
            test_domain.process(OpenAccount(account_id="a1"), asynchronous=False)

        assert excinfo.value is err
        assert AccountHandlersCatchingNestedRuntimeError.outer_runs == 1
        assert test_domain.repository_for(Account).get_or_none("a1") is None
        mock_sleep.assert_not_called()


class CloseAccount(Command, part_of=Account):
    account_id: Identifier(required=True)


class TestThreeLevelNestedRetry:
    @pytest.fixture(autouse=True)
    def register_accounts(self, test_domain):
        test_domain.register(Account)
        test_domain.register(OpenAccount)
        test_domain.register(WriteAccount)
        test_domain.register(CloseAccount)

    def _register_chain(self, test_domain, runs, conflicts):
        class AccountHandlers(CommandHandler, part_of=Account):
            @handle(CloseAccount)
            def first(self, command: CloseAccount) -> None:
                runs["first"] += 1
                current_domain.process(
                    OpenAccount(account_id=command.account_id), asynchronous=False
                )

            @handle(OpenAccount)
            def second(self, command: OpenAccount) -> None:
                runs["second"] += 1
                current_domain.process(
                    WriteAccount(account_id=command.account_id), asynchronous=False
                )

            @handle(WriteAccount)
            def third(self, command: WriteAccount) -> None:
                runs["third"] += 1
                if runs["third"] <= conflicts:
                    raise ExpectedVersionError("stale")
                current_domain.repository_for(Account).add(
                    Account(id=command.account_id, name="written")
                )

        test_domain.register(AccountHandlers)
        test_domain.init(traverse=False)

    @patch("protean.utils.mixins.time.sleep")
    def test_a_conflict_two_levels_down_is_retried_by_the_outermost_handler(
        self, mock_sleep, test_domain
    ):
        runs = {"first": 0, "second": 0, "third": 0}
        self._register_chain(test_domain, runs, conflicts=1)

        test_domain.process(CloseAccount(account_id="a1"), asynchronous=False)

        assert runs == {"first": 2, "second": 2, "third": 2}
        account = test_domain.repository_for(Account).get_or_none("a1")
        assert account is not None
        assert account.name == "written"
        mock_sleep.assert_called_once()

    @patch("protean.utils.mixins.time.sleep")
    def test_retries_are_not_multiplied_across_levels(self, mock_sleep, test_domain):
        runs = {"first": 0, "second": 0, "third": 0}
        self._register_chain(test_domain, runs, conflicts=1_000)

        with pytest.raises(ExpectedVersionError):
            test_domain.process(CloseAccount(account_id="a1"), asynchronous=False)

        attempts = _VERSION_RETRY_DEFAULTS["max_retries"] + 1
        assert runs == {"first": attempts, "second": attempts, "third": attempts}


class Wallet(Aggregate):
    owner: String(max_length=50)


class WalletOpened(Event, part_of=Wallet):
    wallet_id: Identifier(required=True)


class OpenWallet(Command, part_of=Wallet):
    wallet_id: Identifier(required=True)


class FundWallet(Command, part_of=Wallet):
    wallet_id: Identifier(required=True)


class TestNestedRetryOutboxRows:
    """Outbox rows a nested handler writes belong to the outer transaction.

    A failed outer attempt rolls them back with everything else, and the
    retry that succeeds writes them once.
    """

    @pytest.fixture(autouse=True)
    def register_wallets(self, test_domain):
        test_domain.config["enable_outbox"] = True
        test_domain.config["server"]["default_subscription_type"] = "stream"
        test_domain.register(Wallet)
        test_domain.register(WalletOpened)
        test_domain.register(OpenWallet)
        test_domain.register(FundWallet)

    def _register_chain(self, test_domain, runs, fail_inner, fail_outer):
        class WalletHandlers(CommandHandler, part_of=Wallet):
            @handle(OpenWallet)
            def open(self, command: OpenWallet) -> None:
                runs["outer"] += 1
                current_domain.process(
                    FundWallet(wallet_id=command.wallet_id), asynchronous=False
                )
                if runs["outer"] <= fail_outer:
                    raise ExpectedVersionError("stale")

            @handle(FundWallet)
            def fund(self, command: FundWallet) -> None:
                runs["inner"] += 1
                if runs["inner"] <= fail_inner:
                    raise ExpectedVersionError("stale")
                wallet = Wallet(id=command.wallet_id, owner="o")
                wallet.raise_(WalletOpened(wallet_id=wallet.id))
                current_domain.repository_for(Wallet).add(wallet)

        test_domain.register(WalletHandlers)
        test_domain.init(traverse=False)

    def _outbox_types(self, test_domain) -> list[str]:
        rows = test_domain._get_outbox_repo("default").find_unprocessed()
        return [row.type for row in rows]

    @pytest.mark.parametrize(
        "fail_inner, fail_outer",
        [(1, 0), (0, 1)],
        ids=["conflict_in_nested_handler", "conflict_after_nested_handler"],
    )
    @patch("protean.utils.mixins.time.sleep")
    def test_outer_retry_writes_the_nested_outbox_row_once(
        self, mock_sleep, test_domain, fail_inner, fail_outer
    ):
        runs = {"outer": 0, "inner": 0}
        self._register_chain(test_domain, runs, fail_inner, fail_outer)

        test_domain.process(OpenWallet(wallet_id="w1"), asynchronous=False)

        assert runs["outer"] == 2
        assert self._outbox_types(test_domain) == [WalletOpened.__type__]

    @patch("protean.utils.mixins.time.sleep")
    def test_a_failed_outer_transaction_leaves_no_nested_outbox_row(
        self, mock_sleep, test_domain
    ):
        runs = {"outer": 0, "inner": 0}
        self._register_chain(test_domain, runs, fail_inner=0, fail_outer=1_000)

        with pytest.raises(ExpectedVersionError):
            test_domain.process(OpenWallet(wallet_id="w1"), asynchronous=False)

        assert runs["inner"] == _VERSION_RETRY_DEFAULTS["max_retries"] + 1
        assert self._outbox_types(test_domain) == []
        assert test_domain.repository_for(Wallet).get_or_none("w1") is None
