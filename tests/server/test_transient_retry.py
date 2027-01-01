import dataclasses
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import Enum
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest

from protean import Aggregate, Command, CommandHandler, Event, EventHandler
from protean.core.aggregate import apply
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import ConfigurationError, ExpectedVersionError, SendError
from protean.fields import auto, field
from protean.server import Engine
from protean.utils.eventing import Message
from protean.utils.globals import current_domain, current_uow, g
from protean.utils.mixins import (
    _TRANSIENT_RETRY_DEFAULTS,
    _deadline_exceeded_after,
    _get_transient_retry_config,
    _import_exception_type,
    _record_handler_retry,
    _resolve_exception_types,
    _transient_backoff_delay,
    handle,
)
from protean.utils.telemetry import _DOMAIN_METRICS_KEY, get_domain_metrics


class UserStatus(Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"


class UserRegistered(Event, part_of="User"):
    user_id: str
    name: str = field(max_length=50)
    email: str


class UserRenamed(Event, part_of="User"):
    user_id: str
    name: str = field(max_length=50)


class User(Aggregate, event_sourced=True):
    user_id: str = auto(identifier=True)
    name: str = field(max_length=50)
    email: str
    status: UserStatus | None = None

    @classmethod
    def register(cls, user_id: str, name: str, email: str) -> "User":
        user = cls(user_id=user_id, name=name, email=email)
        user.raise_(UserRegistered(user_id=user_id, name=name, email=email))
        return user

    def change_name(self, name: str) -> None:
        self.raise_(UserRenamed(user_id=self.user_id, name=name))

    @apply
    def registered(self, event: UserRegistered) -> None:
        self.user_id = event.user_id
        self.name = event.name
        self.email = event.email
        self.status = UserStatus.INACTIVE.value

    @apply
    def renamed(self, event: UserRenamed) -> None:
        self.name = event.name


class RenameUser(Command, part_of=User):
    user_id: str
    name: str = field(max_length=50)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(UserRegistered)
    test_domain.register(UserRenamed)
    test_domain.register(RenameUser)
    test_domain.init(traverse=False)


def _create_user(test_domain) -> str:
    identifier = str(uuid4())
    with UnitOfWork():
        repo = test_domain.repository_for(User)
        user = User.register(user_id=identifier, name="John", email="john@example.com")
        repo.add(user)
    return identifier


def _enrich(test_domain, name="Jane"):
    command = RenameUser(user_id=str(uuid4()), name=name)
    return test_domain._enrich_command(command, True)


class CustomTransient(Exception):
    pass


@pytest.fixture
def retried_points(test_domain):
    """Send the domain's metrics to an in-memory reader.

    Returns a function that lists the ``protean.handler.retried`` data points
    recorded so far.
    """
    from opentelemetry.sdk.metrics import MeterProvider as SDKMeterProvider
    from opentelemetry.sdk.metrics.export import InMemoryMetricReader
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider as SDKTracerProvider

    resource = Resource.create({"service.name": test_domain.normalized_name})
    reader = InMemoryMetricReader()
    test_domain._otel_meter_provider = SDKMeterProvider(
        resource=resource, metric_readers=[reader]
    )
    test_domain._otel_tracer_provider = SDKTracerProvider(resource=resource)
    test_domain._otel_init_attempted = True
    if hasattr(test_domain, _DOMAIN_METRICS_KEY):
        delattr(test_domain, _DOMAIN_METRICS_KEY)

    def points() -> list:
        data = reader.get_metrics_data()
        if data is None:
            return []
        return [
            point
            for resource_metric in data.resource_metrics
            for scope_metric in resource_metric.scope_metrics
            for metric in scope_metric.metrics
            if metric.name == "protean.handler.retried"
            for point in metric.data.data_points
        ]

    yield points
    if hasattr(test_domain, _DOMAIN_METRICS_KEY):
        delattr(test_domain, _DOMAIN_METRICS_KEY)


class TestTransientRetryDefaults:
    def test_default_values(self):
        assert _TRANSIENT_RETRY_DEFAULTS["enabled"] is False
        assert _TRANSIENT_RETRY_DEFAULTS["max_retries"] == 3
        assert _TRANSIENT_RETRY_DEFAULTS["backoff"] == "exponential"
        assert _TRANSIENT_RETRY_DEFAULTS["base_delay_seconds"] == 0.1
        assert _TRANSIENT_RETRY_DEFAULTS["max_delay_seconds"] == 5.0
        assert _TRANSIENT_RETRY_DEFAULTS["exceptions"] == (
            ConnectionError,
            TimeoutError,
            SendError,
        )

    def test_domain_config_has_transient_retry_section(self, test_domain):
        section = test_domain.config.get("server", {}).get("transient_retry", {})
        for key in (
            "enabled",
            "max_retries",
            "backoff",
            "base_delay_seconds",
            "max_delay_seconds",
            "exceptions",
        ):
            assert key in section

    def test_default_exceptions_resolved_from_dotted_paths(self, test_domain):
        test_domain.config["server"]["transient_retry"]["enabled"] = True
        cfg = _get_transient_retry_config(None)
        assert cfg["exceptions"] == (ConnectionError, TimeoutError, SendError)
        assert cfg["max_retries"] == 3

    def test_custom_overrides(self, test_domain):
        test_domain.config["server"]["transient_retry"] = {
            "enabled": True,
            "max_retries": 5,
            "backoff": "linear",
            "base_delay_seconds": 0.2,
            "max_delay_seconds": 9.0,
            "exceptions": ["builtins.OSError"],
        }
        cfg = _get_transient_retry_config(None)
        assert cfg["max_retries"] == 5
        assert cfg["backoff"] == "linear"
        assert cfg["base_delay_seconds"] == 0.2
        assert cfg["max_delay_seconds"] == 9.0
        assert cfg["exceptions"] == (OSError,)

    @pytest.mark.parametrize(
        "enabled, max_retries",
        [("false", 0), ("true", 3)],
    )
    def test_string_enabled_is_read_as_a_bool(self, test_domain, enabled, max_retries):
        # Environment variable substitution can turn the setting into a string.
        test_domain.config["server"]["transient_retry"]["enabled"] = enabled
        cfg = _get_transient_retry_config(None)
        assert cfg["max_retries"] == max_retries

    def test_invalid_backoff_raises(self, test_domain):
        test_domain.config["server"]["transient_retry"]["enabled"] = True
        test_domain.config["server"]["transient_retry"]["backoff"] = "quadratic"
        with pytest.raises(ConfigurationError, match="Invalid transient retry backoff"):
            _get_transient_retry_config(None)

    def test_invalid_exception_path_raises_when_active(self, test_domain):
        test_domain.config["server"]["transient_retry"]["enabled"] = True
        test_domain.config["server"]["transient_retry"]["exceptions"] = [
            "builtins.NoSuchError"
        ]
        with pytest.raises(ConfigurationError, match="Cannot resolve"):
            _get_transient_retry_config(None)

    def test_invalid_exception_path_ignored_when_disabled(self, test_domain):
        # ``_get_transient_retry_config`` resolves no exception paths while retries are
        # off. A bad path then raises no error. The disabled path also skips the import
        # of the exception modules.
        test_domain.config["server"]["transient_retry"]["exceptions"] = [
            "builtins.NoSuchError"
        ]
        cfg = _get_transient_retry_config(None)
        assert cfg["max_retries"] == 0
        assert cfg["exceptions"] == (ConnectionError, TimeoutError, SendError)

    def test_falls_back_to_defaults_when_no_domain_active(self, test_domain):
        from protean.utils.globals import _domain_context_stack

        ctx = _domain_context_stack.pop()
        try:
            cfg = _get_transient_retry_config(None)
            # Disabled default -> 0 effective retries
            assert cfg["max_retries"] == 0
            assert cfg["exceptions"] == (ConnectionError, TimeoutError, SendError)
        finally:
            _domain_context_stack.push(ctx)

    @pytest.mark.parametrize(
        "setting, reason",
        [
            ({"max_retries": "many"}, "many"),
            ({"max_retries": float("inf")}, "infinity"),
            ({"base_delay_seconds": None}, "NoneType"),
        ],
        ids=["not-a-number", "infinite-retries", "missing-delay"],
    )
    def test_falls_back_to_defaults_on_a_value_that_does_not_convert(
        self, test_domain, caplog, setting, reason
    ):
        test_domain.config["server"]["transient_retry"] = {"enabled": True, **setting}
        with caplog.at_level(logging.WARNING, logger="protean.utils.mixins"):
            cfg = _get_transient_retry_config(None)
        assert cfg["max_retries"] == 0
        assert cfg["exceptions"] == (ConnectionError, TimeoutError, SendError)
        assert "Invalid [server.transient_retry] config" in caplog.text
        assert reason in caplog.text

    @pytest.mark.parametrize("section", ["on", False, 0, ""])
    def test_falls_back_to_defaults_when_section_is_not_a_table(
        self, test_domain, caplog, section
    ):
        test_domain.config["server"]["transient_retry"] = section
        with caplog.at_level(logging.WARNING, logger="protean.utils.mixins"):
            cfg = _get_transient_retry_config(None)
        assert cfg["max_retries"] == 0
        assert "Invalid [server.transient_retry] config" in caplog.text

    def test_an_unexpected_config_error_propagates(self, test_domain):
        # Only a conversion error or a section that is not a table falls back to the
        # defaults.
        class BrokenTable(dict):
            def get(self, *args, **kwargs):
                raise RuntimeError("boom")

        test_domain.config["server"] = BrokenTable()

        with pytest.raises(RuntimeError, match="boom"):
            _get_transient_retry_config(None)


class TestExceptionResolution:
    @pytest.mark.parametrize(
        "path, expected",
        [
            ("ConnectionError", ConnectionError),
            ("builtins.TimeoutError", TimeoutError),
            ("protean.exceptions.SendError", SendError),
        ],
        ids=["bare-builtin", "dotted-builtin", "protean-exception"],
    )
    def test_import_exception_type(self, path, expected):
        assert _import_exception_type(path) is expected

    @pytest.mark.parametrize(
        "spec, expected",
        [
            (ConnectionError, (ConnectionError,)),
            ([ConnectionError, "builtins.OSError"], (ConnectionError, OSError)),
            # A lone dotted-path string resolves, rather than iterating chars.
            ("builtins.OSError", (OSError,)),
        ],
        ids=["single-class", "mixed-iterable", "single-dotted-string"],
    )
    def test_resolve_exception_types(self, spec, expected):
        assert _resolve_exception_types(spec) == expected

    @pytest.mark.parametrize("spec", [123, [123]], ids=["non-iterable", "bad-item"])
    def test_invalid_spec_raises_clear_error(self, spec):
        with pytest.raises(ConfigurationError, match="Invalid transient retry"):
            _resolve_exception_types(spec)

    def test_non_exception_path_raises(self):
        with pytest.raises(ConfigurationError, match="not an exception type"):
            _import_exception_type("builtins.dict")


class TestBackoffStrategies:
    @pytest.mark.parametrize(
        "strategy, base, cap, delays",
        [
            ("exponential", 0.1, 100, [0.1, 0.2, 0.4, 0.8]),
            ("linear", 0.1, 100, [0.1, 0.2, 0.3, 0.4]),
            ("fixed", 0.1, 100, [0.1, 0.1, 0.1, 0.1]),
            ("exponential", 0.5, 1.0, [0.5, 1.0, 1.0, 1.0]),
        ],
        ids=["exponential", "linear", "fixed", "capped-at-max"],
    )
    def test_delays(self, strategy, base, cap, delays):
        assert [
            _transient_backoff_delay(strategy, i, base, cap) for i in range(4)
        ] == pytest.approx(delays)


@dataclass
class HandlerRuns:
    """What the handlers in this module saw during one test."""

    attempts: int = 0
    error: Exception | None = None
    handled_errors: list[Exception] = dataclasses.field(default_factory=list)
    seen_uows: list[UnitOfWork] = dataclasses.field(default_factory=list)
    in_progress_flags: list[bool] = dataclasses.field(default_factory=list)
    nested: dict[str, int] = dataclasses.field(
        default_factory=lambda: {"outer": 0, "inner": 0}
    )


runs = HandlerRuns()


@pytest.fixture(autouse=True)
def reset_runs():
    global runs
    runs = HandlerRuns()


def _fail_first_attempt() -> None:
    runs.attempts += 1
    if runs.attempts == 1:
        raise runs.error


def _fail_every_attempt() -> None:
    runs.attempts += 1
    if runs.error is not None:
        raise runs.error


class FailsOnceHandler(CommandHandler, part_of=User):
    @handle(RenameUser)
    def rename(self, command: RenameUser) -> None:
        _fail_first_attempt()


# The retry metric test reads the handler name ``H``.
class H(CommandHandler, part_of=User, retries=2):
    @handle(RenameUser)
    def rename(self, command: RenameUser) -> None:
        _fail_first_attempt()


class FailsOnceHandlerWithThreeRetries(CommandHandler, part_of=User, retries=3):
    @handle(RenameUser)
    def rename(self, command: RenameUser) -> None:
        _fail_first_attempt()


class FailsOnceHandlerRetryingCustomTransient(
    CommandHandler, part_of=User, retries=2, retry_exceptions=[CustomTransient]
):
    @handle(RenameUser)
    def rename(self, command: RenameUser) -> None:
        _fail_first_attempt()


class RaisingHandler(CommandHandler, part_of=User):
    @handle(RenameUser)
    def rename(self, command: RenameUser) -> None:
        _fail_every_attempt()


class RaisingHandlerWithZeroRetries(CommandHandler, part_of=User, retries=0):
    @handle(RenameUser)
    def rename(self, command: RenameUser) -> None:
        _fail_every_attempt()


class RaisingHandlerWithTwoRetries(CommandHandler, part_of=User, retries=2):
    @handle(RenameUser)
    def rename(self, command: RenameUser) -> None:
        _fail_every_attempt()


class RaisingHandlerWithThreeRetries(CommandHandler, part_of=User, retries=3):
    @handle(RenameUser)
    def rename(self, command: RenameUser) -> None:
        _fail_every_attempt()


class RaisingHandlerRetryingCustomTransient(
    CommandHandler, part_of=User, retries=2, retry_exceptions=[CustomTransient]
):
    @handle(RenameUser)
    def rename(self, command: RenameUser) -> None:
        _fail_every_attempt()


class RaisingHandlerWithFixedBackoff(
    CommandHandler, part_of=User, retries=3, backoff="fixed"
):
    @handle(RenameUser)
    def rename(self, command: RenameUser) -> None:
        _fail_every_attempt()


class RaisingHandlerWithLinearBackoff(
    CommandHandler, part_of=User, retries=3, backoff="linear"
):
    @handle(RenameUser)
    def rename(self, command: RenameUser) -> None:
        _fail_every_attempt()


class RaisingHandlerWithExponentialBackoff(
    CommandHandler, part_of=User, retries=3, backoff="exponential"
):
    @handle(RenameUser)
    def rename(self, command: RenameUser) -> None:
        _fail_every_attempt()


class FailsOnceEventHandler(EventHandler, part_of=User, retries=2):
    @handle(UserRegistered)
    def on_registered(self, event: UserRegistered) -> None:
        _fail_first_attempt()


class FailsOnceEventHandlerRecordingErrors(EventHandler, part_of=User, retries=2):
    @handle(UserRegistered)
    def on_registered(self, event: UserRegistered) -> None:
        _fail_first_attempt()

    @classmethod
    def handle_error(cls, exc: Exception, message: Message) -> None:
        runs.handled_errors.append(exc)


class VersionConflictThenTransientHandler(CommandHandler, part_of=User, retries=1):
    @handle(RenameUser)
    def rename(self, command: RenameUser) -> None:
        runs.attempts += 1
        if runs.attempts == 1:
            raise ExpectedVersionError("version conflict")
        if runs.attempts == 2:
            raise ConnectionError("transient")


class UnitOfWorkRecordingHandler(CommandHandler, part_of=User, retries=3):
    @handle(RenameUser)
    def rename(self, command: RenameUser) -> None:
        runs.attempts += 1
        uow = current_uow._get_current_object()
        # Hold a reference so object identity can't be recycled.
        runs.seen_uows.append(uow)
        runs.in_progress_flags.append(uow.in_progress)
        if runs.attempts < 3:
            raise ConnectionError("transient")


class TestTransientRetryBehavior:
    @pytest.mark.parametrize(
        "handler, domain_enabled, error",
        [
            (FailsOnceHandlerWithThreeRetries, False, ConnectionError("transient")),
            (FailsOnceHandler, True, ConnectionError("transient")),
            (
                FailsOnceHandlerRetryingCustomTransient,
                False,
                CustomTransient("blip"),
            ),
            (H, False, SendError("gateway blip")),
            # Transient enabled per-handler; version retry uses domain defaults.
            (H, False, ExpectedVersionError("conflict")),
        ],
        ids=[
            "per-handler-retries",
            "domain-level-enable",
            "custom-exception-list",
            "send-error",
            "version-conflict",
        ],
    )
    @patch("protean.utils.mixins.time.sleep")
    def test_retries_then_succeeds(
        self, mock_sleep, test_domain, handler, domain_enabled, error
    ):
        test_domain.config["server"]["transient_retry"]["enabled"] = domain_enabled
        runs.error = error

        test_domain.register(handler)
        test_domain.init(traverse=False)

        handler._handle(_enrich(test_domain))

        assert runs.attempts == 2
        mock_sleep.assert_called_once()

    @pytest.mark.parametrize(
        "handler, domain_enabled, error",
        [
            # Without opt-in, a transient error is NOT retried.
            (RaisingHandler, False, ConnectionError("boom")),
            (RaisingHandlerWithThreeRetries, False, ValueError("business rule")),
            (RaisingHandlerWithZeroRetries, True, ConnectionError("boom")),
            # Overriding retry_exceptions drops the default transient set.
            (
                RaisingHandlerRetryingCustomTransient,
                False,
                ConnectionError("not in custom list"),
            ),
        ],
        ids=[
            "disabled-by-default",
            "non-transient-error",
            "zero-retries-beats-domain-enable",
            "custom-list-excludes-defaults",
        ],
    )
    @patch("protean.utils.mixins.time.sleep")
    def test_error_propagates_without_retry(
        self, mock_sleep, test_domain, handler, domain_enabled, error
    ):
        test_domain.config["server"]["transient_retry"]["enabled"] = domain_enabled
        runs.error = error

        test_domain.register(handler)
        test_domain.init(traverse=False)

        with pytest.raises(type(error), match=str(error)):
            handler._handle(_enrich(test_domain))

        assert runs.attempts == 1
        mock_sleep.assert_not_called()


class TestPerHandlerBackoff:
    @pytest.mark.parametrize(
        "handler, base, delays",
        [
            (RaisingHandlerWithFixedBackoff, 0.25, [0.25, 0.25, 0.25]),
            (RaisingHandlerWithLinearBackoff, 0.1, [0.1, 0.2, 0.3]),
            (RaisingHandlerWithExponentialBackoff, 0.1, [0.1, 0.2, 0.4]),
        ],
        ids=["fixed", "linear", "exponential"],
    )
    @patch("protean.utils.mixins.time.sleep")
    def test_exhausts_retries_with_the_handler_backoff(
        self, mock_sleep, test_domain, handler, base, delays
    ):
        runs.error = TimeoutError("still down")

        test_domain.register(handler)
        test_domain.init(traverse=False)
        test_domain.config["server"]["transient_retry"]["base_delay_seconds"] = base

        with pytest.raises(TimeoutError, match="still down"):
            handler._handle(_enrich(test_domain))

        # initial + 3 retries = 4 attempts, 3 sleeps
        assert runs.attempts == 4
        delays_slept = [c.args[0] for c in mock_sleep.call_args_list]
        assert delays_slept == pytest.approx(delays)


class TestEventHandlerTransientRetry:
    @patch("protean.utils.mixins.time.sleep")
    def test_event_handler_retries_on_transient(self, mock_sleep, test_domain):
        runs.error = ConnectionError("transient")

        test_domain.register(FailsOnceEventHandler)
        test_domain.init(traverse=False)

        event = UserRegistered(
            user_id=str(uuid4()), name="John", email="john@example.com"
        )
        FailsOnceEventHandler._handle(event)

        assert runs.attempts == 2
        mock_sleep.assert_called_once()

    @pytest.mark.asyncio
    @patch("protean.utils.mixins.time.sleep")
    async def test_engine_sees_no_failure_when_the_retry_succeeds(
        self, mock_sleep, test_domain
    ):
        runs.error = ConnectionError("transient")

        test_domain.register(FailsOnceEventHandlerRecordingErrors)
        test_domain.init(traverse=False)
        user = User.register(user_id=str(uuid4()), name="John", email="j@example.com")
        message = Message.from_domain_object(user._events[-1])

        engine = Engine(domain=test_domain, test_mode=True)
        assert (
            await engine.handle_message(FailsOnceEventHandlerRecordingErrors, message)
            is True
        )

        assert runs.attempts == 2
        assert runs.handled_errors == []


class TestVersionAndTransientInteraction:
    @patch("protean.utils.mixins.time.sleep")
    def test_independent_counters(self, mock_sleep, test_domain):
        test_domain.register(VersionConflictThenTransientHandler)
        test_domain.init(traverse=False)

        VersionConflictThenTransientHandler._handle(_enrich(test_domain))
        # 1: version conflict (version retry), 2: transient (transient retry), 3: ok
        assert runs.attempts == 3


class TestFreshUnitOfWorkPerAttempt:
    @patch("protean.utils.mixins.time.sleep")
    def test_each_attempt_runs_in_a_fresh_unit_of_work(self, mock_sleep, test_domain):
        # Each attempt needs its own UnitOfWork, so a failed attempt rolls back before
        # the next one starts.
        test_domain.register(UnitOfWorkRecordingHandler)
        test_domain.init(traverse=False)

        UnitOfWorkRecordingHandler._handle(_enrich(test_domain))

        assert runs.attempts == 3
        assert runs.in_progress_flags == [True, True, True]
        assert runs.seen_uows[0] is not runs.seen_uows[1]
        assert runs.seen_uows[1] is not runs.seen_uows[2]
        assert runs.seen_uows[0] is not runs.seen_uows[2]


class TestTransientRetryMetric:
    @patch("protean.utils.mixins.time.sleep")
    def test_retry_records_metric(self, mock_sleep, test_domain, retried_points):
        # Each transient retry adds one to ``protean.handler.retried``.
        runs.error = ConnectionError("transient")

        test_domain.register(H)
        test_domain.init(traverse=False)

        H._handle(_enrich(test_domain))

        points = retried_points()
        assert len(points) == 1
        assert points[0].value == 1
        assert dict(points[0].attributes) == {
            "handler_name": "H",
            "handler_type": "COMMAND_HANDLER",
            "exception": "ConnectionError",
        }

    @patch("protean.utils.mixins.time.sleep")
    def test_exhausted_attempt_is_not_counted_as_a_retry(
        self, mock_sleep, test_domain, retried_points
    ):
        runs.error = ConnectionError("still down")

        test_domain.register(RaisingHandlerWithTwoRetries)
        test_domain.init(traverse=False)

        with pytest.raises(ConnectionError, match="still down"):
            RaisingHandlerWithTwoRetries._handle(_enrich(test_domain))

        assert mock_sleep.call_count == 2
        points = retried_points()
        assert len(points) == 1
        assert points[0].value == 2

    @pytest.mark.parametrize(
        "error",
        [None, ValueError("business rule")],
        ids=["success", "non-transient-error"],
    )
    @patch("protean.utils.mixins.time.sleep")
    def test_metric_not_recorded_without_a_retry(
        self, mock_sleep, test_domain, retried_points, error
    ):
        runs.error = error

        test_domain.register(RaisingHandlerWithTwoRetries)
        test_domain.init(traverse=False)

        if error is None:
            RaisingHandlerWithTwoRetries._handle(_enrich(test_domain))
        else:
            with pytest.raises(ValueError):
                RaisingHandlerWithTwoRetries._handle(_enrich(test_domain))

        assert retried_points() == []


class TestRecordHandlerRetry:
    class _Dummy:
        element_type = None

    def test_no_op_without_active_domain(self, test_domain):
        from protean.utils.globals import _domain_context_stack

        ctx = _domain_context_stack.pop()
        try:
            _record_handler_retry(self._Dummy(), ConnectionError("x"))
        finally:
            _domain_context_stack.push(ctx)

    def test_records_without_element_type(self, test_domain, retried_points, caplog):
        caplog.set_level(logging.DEBUG, logger="protean.utils.mixins")

        _record_handler_retry(self._Dummy(), ConnectionError("x"))

        points = retried_points()
        assert len(points) == 1
        assert dict(points[0].attributes)["handler_type"] == "unknown"
        assert not [
            r
            for r in caplog.records
            if r.name == "protean.utils.mixins"
            and r.getMessage().startswith("Could not record the handler retry metric")
        ]

    def test_swallows_metric_errors(self, test_domain, caplog):
        caplog.set_level(logging.DEBUG, logger="protean.utils.mixins")
        failing = Mock()
        failing.add = Mock(side_effect=RuntimeError("metrics down"))
        get_domain_metrics(test_domain).handler_retried = failing

        _record_handler_retry(self._Dummy(), ConnectionError("x"))

        records = [
            r
            for r in caplog.records
            if r.name == "protean.utils.mixins"
            and r.getMessage() == "Could not record the handler retry metric for _Dummy"
        ]
        assert len(records) == 1
        assert records[0].levelno == logging.DEBUG
        assert str(records[0].exc_info[1]) == "metrics down"


# A retry that started after the command's deadline would run the handler after
# its timeout. The retry loop re-raises the error instead of sleeping.
def _message_with_deadline(test_domain, deadline):
    """Build an in-context message carrying a command ``deadline``."""
    command = RenameUser(user_id=str(uuid4()), name="Jane")
    enriched = test_domain._command_processor.enrich(
        command, asynchronous=True, deadline=deadline
    )
    return Message.from_domain_object(enriched)


class TestDeadlineExceededHelper:
    @pytest.fixture(autouse=True)
    def _clear_context(self):
        yield
        g.pop("message_in_context", None)

    def test_no_message_context_is_unconstrained(self, test_domain):
        g.pop("message_in_context", None)
        assert _deadline_exceeded_after(10.0) is False

    def test_no_domain_context_is_unconstrained(self, test_domain):
        # Without a domain context, ``g`` is unbound. The guard then returns False and
        # does not raise. A handler called outside a domain context still retries.
        from protean.utils.globals import _domain_context_stack

        ctx = _domain_context_stack.pop()
        try:
            assert _deadline_exceeded_after(10.0) is False
        finally:
            _domain_context_stack.push(ctx)

    def test_message_without_deadline_is_unconstrained(self, test_domain):
        g.message_in_context = _message_with_deadline(test_domain, None)
        assert _deadline_exceeded_after(10.0) is False

    @pytest.mark.parametrize(
        "offset, delay, exceeded",
        [
            (timedelta(seconds=-1), 0.0, True),
            (timedelta(minutes=5), 0.1, False),
            # Sleeping an hour would start the next attempt well past the deadline.
            (timedelta(seconds=1), 3600.0, True),
        ],
        ids=["past-deadline", "far-future-deadline", "deadline-within-backoff"],
    )
    def test_deadline_against_the_next_attempt(
        self, test_domain, offset, delay, exceeded
    ):
        deadline = datetime.now(UTC) + offset
        g.message_in_context = _message_with_deadline(test_domain, deadline)
        assert _deadline_exceeded_after(delay) is exceeded


class TestRetryRespectsDeadline:
    @pytest.fixture(autouse=True)
    def _clear_context(self):
        yield
        g.pop("message_in_context", None)

    @pytest.mark.parametrize(
        "offset, handler, base",
        [
            (timedelta(seconds=-1), RaisingHandlerWithExponentialBackoff, None),
            # Huge backoff so the next attempt would start past the 1s deadline.
            (timedelta(seconds=1), RaisingHandlerWithFixedBackoff, 3600),
        ],
        ids=["deadline-passed", "deadline-within-backoff"],
    )
    @patch("protean.utils.mixins.time.sleep")
    def test_transient_retry_stops_at_the_deadline(
        self, mock_sleep, test_domain, offset, handler, base
    ):
        runs.error = ConnectionError("transient")

        test_domain.register(handler)
        test_domain.init(traverse=False)
        if base is not None:
            test_domain.config["server"]["transient_retry"]["base_delay_seconds"] = base

        deadline = datetime.now(UTC) + offset
        g.message_in_context = _message_with_deadline(test_domain, deadline)
        with pytest.raises(ConnectionError):
            handler._handle(_enrich(test_domain))

        assert runs.attempts == 1
        mock_sleep.assert_not_called()

    @patch("protean.utils.mixins.time.sleep")
    def test_retry_proceeds_when_deadline_far_future(self, mock_sleep, test_domain):
        future = datetime.now(UTC) + timedelta(minutes=5)
        runs.error = ConnectionError("transient")

        test_domain.register(FailsOnceHandlerWithThreeRetries)
        test_domain.init(traverse=False)

        g.message_in_context = _message_with_deadline(test_domain, future)
        FailsOnceHandlerWithThreeRetries._handle(_enrich(test_domain))

        assert runs.attempts == 2
        mock_sleep.assert_called_once()

    @patch("protean.utils.mixins.time.sleep")
    def test_version_retry_stops_when_deadline_passed(self, mock_sleep, test_domain):
        past = datetime.now(UTC) - timedelta(seconds=1)
        runs.error = ExpectedVersionError("conflict")

        test_domain.register(RaisingHandler)
        test_domain.init(traverse=False)

        g.message_in_context = _message_with_deadline(test_domain, past)
        with pytest.raises(ExpectedVersionError):
            RaisingHandler._handle(_enrich(test_domain))

        assert runs.attempts == 1
        mock_sleep.assert_not_called()


class Account(Aggregate):
    name: str | None = field(max_length=50, default=None)


class OpenAccount(Command, part_of=Account):
    account_id: str


class WriteAccount(Command, part_of=Account):
    account_id: str


class AccountHandlers(CommandHandler, part_of=Account):
    @handle(OpenAccount)
    def open(self, command: OpenAccount) -> None:
        runs.nested["outer"] += 1
        current_domain.process(
            WriteAccount(account_id=command.account_id), asynchronous=False
        )

    @handle(WriteAccount)
    def write(self, command: WriteAccount) -> None:
        runs.nested["inner"] += 1
        if runs.nested["inner"] == 1:
            raise ConnectionError("transient")
        current_domain.repository_for(Account).add(
            Account(id=command.account_id, name="written")
        )


class FailingWriteAccountHandlers(CommandHandler, part_of=Account):
    @handle(WriteAccount)
    def write(self, command: WriteAccount) -> None:
        runs.nested["inner"] += 1
        raise ConnectionError("transient")


class OuterHandlers(CommandHandler, part_of=Account):
    @handle(OpenAccount)
    def open(self, command: OpenAccount) -> None:
        runs.nested["outer"] += 1
        current_domain.process(
            WriteAccount(account_id=command.account_id), asynchronous=False
        )


class InnerHandlers(
    CommandHandler,
    part_of=Account,
    retries=3,
    retry_exceptions=[ConnectionError],
):
    @handle(WriteAccount)
    def write(self, command: WriteAccount) -> None:
        runs.nested["inner"] += 1
        raise ConnectionError("transient")


class TestNestedHandlerTransientRetry:
    @patch("protean.utils.mixins.time.sleep")
    def test_transient_error_in_nested_handler_is_retried_by_the_outer_handler(
        self, mock_sleep, test_domain
    ):
        test_domain.register(Account)
        test_domain.register(OpenAccount)
        test_domain.register(WriteAccount)
        test_domain.register(AccountHandlers)
        test_domain.init(traverse=False)
        test_domain.config["server"]["transient_retry"]["enabled"] = True
        test_domain.config["server"]["transient_retry"]["exceptions"] = [
            "ConnectionError"
        ]

        test_domain.process(OpenAccount(account_id="a1"), asynchronous=False)

        assert runs.nested["inner"] == 2
        assert runs.nested["outer"] == 2
        account = test_domain.repository_for(Account).get_or_none("a1")
        assert account is not None
        assert account.name == "written"
        mock_sleep.assert_called_once()

    @patch("protean.utils.mixins.time.sleep")
    def test_transient_error_inside_an_open_unit_of_work_is_not_retried(
        self, mock_sleep, test_domain
    ):
        test_domain.register(Account)
        test_domain.register(WriteAccount)
        test_domain.register(FailingWriteAccountHandlers)
        test_domain.init(traverse=False)
        test_domain.config["server"]["transient_retry"]["enabled"] = True
        test_domain.config["server"]["transient_retry"]["exceptions"] = [
            "ConnectionError"
        ]

        with pytest.raises(ConnectionError):
            with UnitOfWork():
                test_domain.process(WriteAccount(account_id="a1"), asynchronous=False)

        assert runs.nested["inner"] == 1
        mock_sleep.assert_not_called()

    @patch("protean.utils.mixins.time.sleep")
    def test_a_nested_handlers_own_retry_policy_does_not_apply(
        self, mock_sleep, test_domain
    ):
        test_domain.register(Account)
        test_domain.register(OpenAccount)
        test_domain.register(WriteAccount)
        test_domain.register(OuterHandlers)
        test_domain.register(InnerHandlers)
        test_domain.init(traverse=False)

        with pytest.raises(ConnectionError):
            test_domain.process(OpenAccount(account_id="a1"), asynchronous=False)

        assert runs.nested == {"outer": 1, "inner": 1}
        mock_sleep.assert_not_called()

    def test_a_nested_handlers_invalid_retry_settings_raise(self, test_domain):
        class MisconfiguredHandlers(
            CommandHandler,
            part_of=Account,
            retries=1,
            retry_exceptions=["no_such_module.NoSuchError"],
        ):
            @handle(WriteAccount)
            def write(self, command: WriteAccount) -> None:
                runs.nested["inner"] += 1

        test_domain.register(Account)
        test_domain.register(WriteAccount)
        test_domain.register(MisconfiguredHandlers)
        test_domain.init(traverse=False)

        with pytest.raises(ConfigurationError):
            with UnitOfWork():
                test_domain.process(WriteAccount(account_id="a1"), asynchronous=False)

        assert runs.nested["inner"] == 0
