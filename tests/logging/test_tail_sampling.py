import json
import logging
import time
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pytest
import structlog
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from protean import Aggregate, Command, CommandHandler, Domain
from protean.fields import auto, field
from protean.integrations.fastapi import DomainContextMiddleware
from protean.utils import logging as protean_logging
from protean.utils.logging import (
    ProteanRedactionFilter,
    TailSamplingFilter,
    TailSamplingProcessor,
    http_access_logger,
)
from protean.utils.mixins import handle


class Widget(Aggregate):
    widget_id: str = auto(identifier=True)
    name: str | None = None


class PlaceOrder(Command, part_of=Widget):
    widget_id: str = field(identifier=True)
    name: str | None = None


class UpdateProfile(Command, part_of=Widget):
    widget_id: str = field(identifier=True)
    name: str | None = None


class FailingCommand(Command, part_of=Widget):
    widget_id: str = field(identifier=True)


class SuccessHandler(CommandHandler, part_of=Widget):
    @handle(PlaceOrder)
    def handle_place(self, command: PlaceOrder) -> None:
        pass


class UpdateHandler(CommandHandler, part_of=Widget):
    @handle(UpdateProfile)
    def handle_update(self, command: UpdateProfile) -> None:
        pass


class SlowHandler(CommandHandler, part_of=Widget):
    @handle(PlaceOrder)
    def handle_slow(self, command: PlaceOrder) -> None:
        # 60 ms exceeds the 10 ms threshold that TestSamplingKeepsSlow sets.
        time.sleep(0.06)


class FailingHandler(CommandHandler, part_of=Widget):
    @handle(FailingCommand)
    def handle_fail(self, command: FailingCommand) -> None:
        raise ValueError("boom")


def _access_records(caplog) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == "protean.access"]


def _fake_access_record(
    level: int = logging.INFO,
    status: str = "ok",
    message_type: str = "SomeCommand",
    name: str = "protean.access",
) -> logging.LogRecord:
    record = logging.LogRecord(
        name=name,
        level=level,
        pathname="",
        lineno=0,
        msg="access.handler_completed",
        args=(),
        exc_info=None,
    )
    record.status = status  # type: ignore[attr-defined]
    record.message_type = message_type  # type: ignore[attr-defined]
    return record


@pytest.fixture
def install_sampling_filter() -> Iterator:
    """Yield a callable that installs a ``TailSamplingFilter`` on ``protean.access``.

    The callable takes the filter's keyword arguments. Teardown removes every
    filter the test installed.
    """
    access_logger = logging.getLogger("protean.access")
    original_filters = list(access_logger.filters)
    installed: list[TailSamplingFilter] = []

    def _install(**kwargs) -> TailSamplingFilter:
        f = TailSamplingFilter(**kwargs)
        access_logger.addFilter(f)
        installed.append(f)
        return f

    try:
        yield _install
    finally:
        for f in installed:
            access_logger.removeFilter(f)
        access_logger.filters = original_filters


class TestTailSamplingFilterRules:
    # The filter applies its rules in order and stops at the first rule that
    # matches.

    def test_errors_always_kept_at_zero_rate(self):
        f = TailSamplingFilter(default_rate=0.0)
        record = _fake_access_record(level=logging.ERROR, status="failed")
        assert f.filter(record) is True
        assert record.sampling_decision == "kept"  # type: ignore[attr-defined]
        assert record.sampling_rule == "error"  # type: ignore[attr-defined]
        assert record.sampling_rate == 1.0  # type: ignore[attr-defined]

    def test_error_level_kept_even_without_failed_status(self):
        f = TailSamplingFilter(default_rate=0.0)
        record = _fake_access_record(level=logging.ERROR, status="ok")
        assert f.filter(record) is True
        assert record.sampling_rule == "error"  # type: ignore[attr-defined]

    def test_slow_always_kept_at_zero_rate(self):
        f = TailSamplingFilter(default_rate=0.0)
        record = _fake_access_record(status="slow", level=logging.WARNING)
        assert f.filter(record) is True
        assert record.sampling_rule == "slow"  # type: ignore[attr-defined]
        assert record.sampling_rate == 1.0  # type: ignore[attr-defined]

    def test_critical_stream_always_kept_at_zero_rate(self):
        f = TailSamplingFilter(default_rate=0.0, critical_streams=["Payment*", "Auth*"])
        record = _fake_access_record(status="ok", message_type="PaymentProcessed")
        assert f.filter(record) is True
        assert record.sampling_rule == "critical_stream"  # type: ignore[attr-defined]
        assert record.sampling_rate == 1.0  # type: ignore[attr-defined]

    def test_critical_stream_non_match_dropped_at_zero_rate(self):
        f = TailSamplingFilter(default_rate=0.0, critical_streams=["Payment*"])
        record = _fake_access_record(status="ok", message_type="OrderPlaced")
        assert f.filter(record) is False

    def test_random_sample_full_rate_keeps_everything(self):
        f = TailSamplingFilter(default_rate=1.0)
        record = _fake_access_record(status="ok", message_type="UpdateProfile")
        assert f.filter(record) is True
        assert record.sampling_rule == "random"  # type: ignore[attr-defined]
        assert record.sampling_rate == 1.0  # type: ignore[attr-defined]

    def test_random_sample_zero_rate_drops_happy_path(self):
        f = TailSamplingFilter(default_rate=0.0)
        record = _fake_access_record(status="ok", message_type="UpdateProfile")
        assert f.filter(record) is False

    def test_random_sample_applied_rate_shows_configured_rate(self):
        f = TailSamplingFilter(default_rate=0.05)
        with patch("protean.utils.logging.random.random", return_value=0.0):
            record = _fake_access_record(status="ok", message_type="UpdateProfile")
            assert f.filter(record) is True
        assert record.sampling_rate == 0.05  # type: ignore[attr-defined]

    def test_always_keep_errors_disabled_allows_drop(self):
        f = TailSamplingFilter(default_rate=0.0, always_keep_errors=False)
        record = _fake_access_record(level=logging.ERROR, status="failed")
        assert f.filter(record) is False

    def test_always_keep_slow_disabled_allows_drop(self):
        f = TailSamplingFilter(default_rate=0.0, always_keep_slow=False)
        record = _fake_access_record(status="slow", level=logging.WARNING)
        assert f.filter(record) is False

    def test_non_access_logger_is_passthrough(self):
        f = TailSamplingFilter(default_rate=0.0)
        record = logging.LogRecord(
            name="protean.server.engine",
            level=logging.INFO,
            pathname="",
            lineno=0,
            msg="engine started",
            args=(),
            exc_info=None,
        )
        assert f.filter(record) is True
        assert not hasattr(record, "sampling_decision")
        assert not hasattr(record, "sampling_rule")

    def test_nested_access_logger_namespace_is_sampled(self):
        f = TailSamplingFilter(default_rate=1.0)
        record = _fake_access_record(
            status="ok",
            message_type="GET /orders",
            name="protean.access.http",
        )
        assert f.filter(record) is True
        assert record.sampling_rule == "random"  # type: ignore[attr-defined]


class TestTailSamplingProcessor:
    # TailSamplingProcessor applies the rules of TailSamplingFilter to structlog
    # event dicts.

    def test_non_access_logger_passthrough(self):
        proc = TailSamplingProcessor(default_rate=0.0)
        event = {"logger": "protean.server.engine", "event": "started"}
        out = proc(None, "info", event)
        assert out is event
        assert "sampling_decision" not in out

    def test_error_event_kept(self):
        proc = TailSamplingProcessor(default_rate=0.0)
        event = {
            "logger": "protean.access",
            "level": "error",
            "status": "failed",
            "event": "access.handler_failed",
        }
        out = proc(None, "error", event)
        assert out["sampling_decision"] == "kept"
        assert out["sampling_rule"] == "error"
        assert out["sampling_rate"] == 1.0

    def test_slow_event_kept(self):
        proc = TailSamplingProcessor(default_rate=0.0)
        event = {"logger": "protean.access", "level": "warning", "status": "slow"}
        out = proc(None, "warning", event)
        assert out["sampling_rule"] == "slow"

    def test_critical_stream_kept(self):
        proc = TailSamplingProcessor(default_rate=0.0, critical_streams=["Payment*"])
        event = {
            "logger": "protean.access",
            "level": "info",
            "status": "ok",
            "message_type": "PaymentProcessed",
        }
        out = proc(None, "info", event)
        assert out["sampling_rule"] == "critical_stream"

    def test_critical_stream_configured_but_no_match_falls_through(self):
        proc = TailSamplingProcessor(default_rate=0.0, critical_streams=["Payment*"])
        event = {
            "logger": "protean.access",
            "level": "info",
            "status": "ok",
            "message_type": "OrderPlaced",
        }
        with pytest.raises(structlog.DropEvent):
            proc(None, "info", event)

    def test_level_fatal_kept_as_error(self):
        # ``fatal`` is the stdlib alias of ``CRITICAL``, which ranks above ERROR.
        proc = TailSamplingProcessor(default_rate=0.0)
        event = {
            "logger": "protean.access",
            "level": "fatal",
            "status": "ok",
        }
        out = proc(None, "error", event)
        assert out["sampling_rule"] == "error"

    def test_already_sampled_event_passes_through(self):
        # The stdlib filter marks a record first. The record then passes through
        # the ``foreign_pre_chain`` of ``ProcessorFormatter`` to the processor. A
        # second sample there would draw random() again and could override the
        # filter's keep decision.
        proc = TailSamplingProcessor(default_rate=0.0)
        event = {
            "logger": "protean.access",
            "level": "info",
            "status": "ok",
            "message_type": "UpdateProfile",
            # TailSamplingFilter has already set these three keys.
            "sampling_decision": "kept",
            "sampling_rule": "random",
            "sampling_rate": 0.05,
        }
        out = proc(None, "info", event)
        assert out is event
        assert out["sampling_decision"] == "kept"
        assert out["sampling_rule"] == "random"
        assert out["sampling_rate"] == 0.05

    def test_stdlib_record_from_formatter_passes_through(self):
        # ``ProcessorFormatter`` marks a stdlib record with ``_record``. A drop
        # here would raise ``DropEvent`` out of the logging call.
        proc = TailSamplingProcessor(default_rate=0.0)
        event = {
            "logger": "protean.access.custom",
            "level": "info",
            "event": "custom",
            "_record": object(),
            "_from_structlog": False,
        }
        out = proc(None, "info", event)
        assert out is event
        assert "sampling_decision" not in out

    def test_random_drop_raises_drop_event(self):
        proc = TailSamplingProcessor(default_rate=0.0)
        event = {
            "logger": "protean.access",
            "level": "info",
            "status": "ok",
            "message_type": "UpdateProfile",
        }
        with pytest.raises(structlog.DropEvent):
            proc(None, "info", event)

    def test_random_keep_at_full_rate(self):
        proc = TailSamplingProcessor(default_rate=1.0)
        event = {
            "logger": "protean.access",
            "level": "info",
            "status": "ok",
            "message_type": "UpdateProfile",
        }
        out = proc(None, "info", event)
        assert out["sampling_rule"] == "random"
        assert out["sampling_rate"] == 1.0

    def test_sub_logger_namespace_is_sampled(self):
        proc = TailSamplingProcessor(default_rate=0.0)
        event = {
            "logger": "protean.access.http",
            "level": "info",
            "status": "ok",
            "message_type": "GET /orders",
        }
        with pytest.raises(structlog.DropEvent):
            proc(None, "info", event)


class TestCriticalStreamGlobMatching:
    # ``critical_streams`` patterns are fnmatch globs.

    def _keeps(self, patterns: list[str], message_type: str) -> bool:
        """Return whether the critical_streams rule keeps an ``ok`` record at rate 0.0."""
        f = TailSamplingFilter(default_rate=0.0, critical_streams=patterns)
        record = _fake_access_record(status="ok", message_type=message_type)
        kept = f.filter(record)
        if not kept:
            return False
        return getattr(record, "sampling_rule", None) == "critical_stream"

    def test_prefix_wildcard_matches(self):
        assert self._keeps(["Pay*", "Auth*"], "PaymentProcessed")
        assert self._keeps(["Pay*", "Auth*"], "AuthLoginFailed")
        assert not self._keeps(["Pay*", "Auth*"], "OrderPlaced")

    def test_empty_message_type_never_matches(self):
        assert not self._keeps(["Pay*"], "")

    def test_non_string_message_type_never_matches(self):
        assert not self._keeps(["Pay*"], 123)  # type: ignore[arg-type]
        assert not self._keeps(["Pay*"], b"Payment")  # type: ignore[arg-type]

    def test_empty_patterns_skip_the_rule(self):
        assert not self._keeps([], "PaymentProcessed")

    def test_fnmatch_semantics_case_sensitive(self):
        # Case-sensitive matching keeps a lookalike such as ``pay`` out of retention.
        assert self._keeps(["PAY"], "PAY")
        assert not self._keeps(["PAY"], "pay")


class TestSamplingDisabledByDefault:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Widget)
        test_domain.register(PlaceOrder)
        test_domain.register(SuccessHandler)
        test_domain.init(traverse=False)

    def test_all_events_emit_when_disabled(self, test_domain, caplog):
        count = 10
        with caplog.at_level(logging.DEBUG, logger="protean.access"):
            for _ in range(count):
                test_domain.process(PlaceOrder(widget_id=str(uuid4()), name="widget"))

        cmd_records = [
            r for r in _access_records(caplog) if getattr(r, "kind", "") == "command"
        ]
        assert len(cmd_records) == count
        for rec in cmd_records:
            assert not hasattr(rec, "sampling_decision")


class TestSamplingKeepsErrors:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain, install_sampling_filter):
        install_sampling_filter(default_rate=0.0)
        test_domain.register(Widget)
        test_domain.register(FailingCommand)
        test_domain.register(FailingHandler)
        test_domain.init(traverse=False)

    def test_error_wide_event_emitted(self, test_domain, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.access"):
            with pytest.raises(ValueError, match="boom"):
                test_domain.process(FailingCommand(widget_id=str(uuid4())))

        records = [
            r for r in _access_records(caplog) if getattr(r, "kind", "") == "command"
        ]
        assert len(records) == 1
        record = records[0]
        assert record.status == "failed"
        assert record.sampling_decision == "kept"  # type: ignore[attr-defined]
        assert record.sampling_rule == "error"  # type: ignore[attr-defined]
        assert record.sampling_rate == 1.0  # type: ignore[attr-defined]


class TestSamplingKeepsSlow:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain, install_sampling_filter):
        install_sampling_filter(default_rate=0.0)
        test_domain.config["logging"]["slow_handler_threshold_ms"] = 10
        test_domain.register(Widget)
        test_domain.register(PlaceOrder)
        test_domain.register(SlowHandler)
        test_domain.init(traverse=False)

    def test_slow_wide_event_emitted(self, test_domain, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.access"):
            test_domain.process(PlaceOrder(widget_id=str(uuid4()), name="widget"))

        records = _access_records(caplog)
        slow = [r for r in records if getattr(r, "status", "") == "slow"]
        assert len(slow) >= 1
        record = slow[0]
        assert record.sampling_decision == "kept"  # type: ignore[attr-defined]
        assert record.sampling_rule == "slow"  # type: ignore[attr-defined]
        assert record.sampling_rate == 1.0  # type: ignore[attr-defined]


class TestSamplingKeepsCriticalStream:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain, install_sampling_filter):
        # A message_type carries the domain and the version, as in
        # "Test.PlaceOrder.v1". The glob matches that shape for any version.
        install_sampling_filter(default_rate=0.0, critical_streams=["*.PlaceOrder.*"])
        test_domain.register(Widget)
        test_domain.register(PlaceOrder)
        test_domain.register(UpdateProfile)
        test_domain.register(SuccessHandler)
        test_domain.register(UpdateHandler)
        test_domain.init(traverse=False)

    def test_critical_stream_kept_non_match_dropped(self, test_domain, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.access"):
            test_domain.process(PlaceOrder(widget_id=str(uuid4()), name="widget"))
            test_domain.process(UpdateProfile(widget_id=str(uuid4()), name="widget"))

        cmd_records = [
            r for r in _access_records(caplog) if getattr(r, "kind", "") == "command"
        ]
        kept_types = {r.message_type: r for r in cmd_records}
        place_order_types = [t for t in kept_types if "PlaceOrder" in t]
        assert len(place_order_types) == 1, (
            f"expected PlaceOrder wide event to be kept, got {list(kept_types)}"
        )
        kept = kept_types[place_order_types[0]]
        assert kept.sampling_rule == "critical_stream"  # type: ignore[attr-defined]
        assert kept.sampling_rate == 1.0  # type: ignore[attr-defined]
        # UpdateProfile matches no critical stream, so it drops at default_rate 0.
        update_types = [t for t in kept_types if "UpdateProfile" in t]
        assert update_types == []


class TestRandomSamplingRateExtremes:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Widget)
        test_domain.register(PlaceOrder)
        test_domain.register(SuccessHandler)
        test_domain.init(traverse=False)

    def test_full_rate_keeps_everything(
        self, test_domain, caplog, install_sampling_filter
    ):
        install_sampling_filter(default_rate=1.0)
        count = 10
        with caplog.at_level(logging.DEBUG, logger="protean.access"):
            for _ in range(count):
                test_domain.process(PlaceOrder(widget_id=str(uuid4()), name="widget"))

        cmd_records = [
            r for r in _access_records(caplog) if getattr(r, "kind", "") == "command"
        ]
        assert len(cmd_records) == count
        for rec in cmd_records:
            assert rec.sampling_decision == "kept"  # type: ignore[attr-defined]
            assert rec.sampling_rule == "random"  # type: ignore[attr-defined]
            assert rec.sampling_rate == 1.0  # type: ignore[attr-defined]

    def test_zero_rate_drops_happy_path(
        self, test_domain, caplog, install_sampling_filter
    ):
        install_sampling_filter(default_rate=0.0)
        count = 10
        with caplog.at_level(logging.DEBUG, logger="protean.access"):
            for _ in range(count):
                test_domain.process(PlaceOrder(widget_id=str(uuid4()), name="widget"))

        cmd_records = [
            r for r in _access_records(caplog) if getattr(r, "kind", "") == "command"
        ]
        assert cmd_records == []


class TestRandomSamplingMetadata:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain, install_sampling_filter):
        install_sampling_filter(default_rate=0.05)
        test_domain.register(Widget)
        test_domain.register(PlaceOrder)
        test_domain.register(SuccessHandler)
        test_domain.init(traverse=False)

    def test_random_kept_metadata(self, test_domain, caplog):
        with patch("protean.utils.logging.random.random", return_value=0.0):
            with caplog.at_level(logging.DEBUG, logger="protean.access"):
                test_domain.process(PlaceOrder(widget_id=str(uuid4()), name="widget"))

        records = [
            r for r in _access_records(caplog) if getattr(r, "kind", "") == "command"
        ]
        assert len(records) == 1
        record = records[0]
        assert record.sampling_decision == "kept"  # type: ignore[attr-defined]
        assert record.sampling_rule == "random"  # type: ignore[attr-defined]
        assert record.sampling_rate == 0.05  # type: ignore[attr-defined]


class TestNonAccessLoggersUnaffected:
    def test_non_access_logger_not_dropped(
        self, test_domain, caplog, install_sampling_filter
    ):
        install_sampling_filter(default_rate=0.0)
        logger = logging.getLogger("protean.server.engine")
        with caplog.at_level(logging.DEBUG, logger="protean.server.engine"):
            logger.info("engine.started")

        engine_records = [
            r for r in caplog.records if r.name == "protean.server.engine"
        ]
        assert len(engine_records) == 1
        assert not hasattr(engine_records[0], "sampling_decision")


def _clear_root_logger() -> None:
    root = logging.getLogger()
    root.handlers.clear()
    root.filters.clear()
    root.setLevel(logging.WARNING)


def _clear_access_logger() -> None:
    for name in ("protean.access", "protean.access.http"):
        access = logging.getLogger(name)
        for f in list(access.filters):
            if isinstance(f, TailSamplingFilter):
                access.removeFilter(f)


def _domain_with_sampling(name: str, sampling: dict) -> Domain:
    return Domain(
        root_path=str(Path(__file__).parent),
        name=name,
        config={"logging": {"sampling": sampling}},
    )


def _sampling_filters(logger_name: str) -> list[TailSamplingFilter]:
    filters = logging.getLogger(logger_name).filters
    return [f for f in filters if isinstance(f, TailSamplingFilter)]


@pytest.mark.no_test_domain
class TestDomainConfigureLoggingWiresSampling:
    def setup_method(self) -> None:
        structlog.reset_defaults()
        _clear_root_logger()
        _clear_access_logger()

    def teardown_method(self) -> None:
        _clear_root_logger()
        _clear_access_logger()
        structlog.reset_defaults()

    def test_sampling_enabled_installs_filter(self):
        domain = Domain(
            root_path=str(Path(__file__).parent),
            name="TestSamplingEnabled",
            config={
                "logging": {
                    "sampling": {
                        "enabled": True,
                        "default_rate": 0.1,
                        "critical_streams": ["Payment*"],
                    }
                }
            },
        )
        domain.configure_logging()

        for name in ("protean.access", "protean.access.http"):
            access = logging.getLogger(name)
            installed = [f for f in access.filters if isinstance(f, TailSamplingFilter)]
            assert len(installed) == 1
            assert installed[0].default_rate == 0.1
            assert installed[0].critical_streams == ("Payment*",)

    def test_sampling_disabled_does_not_install_filter(self):
        domain = Domain(
            root_path=str(Path(__file__).parent),
            name="TestSamplingDisabled",
            config={"logging": {"sampling": {"enabled": False}}},
        )
        domain.configure_logging()

        for name in ("protean.access", "protean.access.http"):
            access = logging.getLogger(name)
            assert not any(isinstance(f, TailSamplingFilter) for f in access.filters)

    def test_repeated_configure_does_not_duplicate_filter(self):
        domain = Domain(
            root_path=str(Path(__file__).parent),
            name="TestSamplingIdempotent",
            config={"logging": {"sampling": {"enabled": True}}},
        )
        domain.configure_logging()
        domain.configure_logging()

        for name in ("protean.access", "protean.access.http"):
            access = logging.getLogger(name)
            installed = [f for f in access.filters if isinstance(f, TailSamplingFilter)]
            assert len(installed) == 1

    def test_later_call_replaces_critical_streams(self):
        _domain_with_sampling(
            "SamplingPayments", {"enabled": True, "critical_streams": ["Payment*"]}
        ).configure_logging()
        _domain_with_sampling(
            "SamplingOrders", {"enabled": True, "critical_streams": ["Order*"]}
        ).configure_logging()

        for name in ("protean.access", "protean.access.http"):
            installed = _sampling_filters(name)
            assert len(installed) == 1
            assert installed[0].critical_streams == ("Order*",)

    def test_later_disabled_call_removes_filter(self):
        _domain_with_sampling("SamplingOn", {"enabled": True}).configure_logging()
        for name in ("protean.access", "protean.access.http"):
            assert len(_sampling_filters(name)) == 1

        _domain_with_sampling("SamplingOff", {"enabled": False}).configure_logging()

        for name in ("protean.access", "protean.access.http"):
            assert _sampling_filters(name) == []

    @pytest.mark.parametrize(
        ("sampling", "expected_rates"),
        [({"enabled": True, "default_rate": 0.5}, [0.5]), ({"enabled": False}, [])],
    )
    def test_filter_attached_by_the_caller_is_replaced_or_removed(
        self, sampling, expected_rates
    ):
        names = ("protean.access", "protean.access.http")
        attached = {name: TailSamplingFilter(default_rate=0.1) for name in names}
        for name in names:
            logging.getLogger(name).addFilter(attached[name])

        _domain_with_sampling("SamplingAttached", sampling).configure_logging()

        for name in names:
            assert attached[name] not in logging.getLogger(name).filters
            assert [f.default_rate for f in _sampling_filters(name)] == expected_rates

    def test_changed_config_on_one_domain_replaces_filter(self):
        domain = _domain_with_sampling(
            "SamplingChanged", {"enabled": True, "default_rate": 0.1}
        )
        domain.configure_logging()

        domain.config["logging"]["sampling"].update(
            default_rate=0.5, always_keep_errors=False, always_keep_slow=False
        )
        domain.configure_logging()

        for name in ("protean.access", "protean.access.http"):
            installed = _sampling_filters(name)
            assert len(installed) == 1
            assert installed[0].default_rate == 0.5
            assert installed[0].always_keep_errors is False
            assert installed[0].always_keep_slow is False

    def test_repeated_call_keeps_filter_order(self):
        domain = _domain_with_sampling(
            "SamplingOrder",
            {"enabled": True, "default_rate": 0.0, "critical_streams": ["Pay*"]},
        )
        before, after = logging.Filter(), ProteanRedactionFilter(["message_type"])
        loggers = [
            logging.getLogger(name)
            for name in ("protean.access", "protean.access.http")
        ]
        try:
            for access in loggers:
                access.addFilter(before)
            domain.configure_logging()
            for access in loggers:
                access.addFilter(after)

            domain.configure_logging()

            for access in loggers:
                [sampling] = _sampling_filters(access.name)
                assert access.filters == [before, sampling, after]
                record = logging.makeLogRecord(
                    {
                        "name": access.name,
                        "levelno": logging.INFO,
                        "message_type": "Payment.Made.v1",
                    }
                )
                assert access.filter(record)
                assert record.sampling_rule == "critical_stream"  # type: ignore[attr-defined]
        finally:
            for access in loggers:
                access.removeFilter(before)
                access.removeFilter(after)

    def test_reenabled_sampling_goes_before_redaction(self):
        domain = _domain_with_sampling(
            "SamplingReenabled",
            {"enabled": True, "default_rate": 0.0, "critical_streams": ["Pay*"]},
        )
        before, redaction = logging.Filter(), ProteanRedactionFilter(["message_type"])
        loggers = [
            logging.getLogger(name)
            for name in ("protean.access", "protean.access.http")
        ]
        try:
            domain.configure_logging()
            for access in loggers:
                access.addFilter(before)
                access.addFilter(redaction)

            domain.config["logging"]["sampling"]["enabled"] = False
            domain.configure_logging()
            for access in loggers:
                assert access.filters == [before, redaction]

            domain.config["logging"]["sampling"]["enabled"] = True
            domain.configure_logging()

            for access in loggers:
                [sampling] = _sampling_filters(access.name)
                assert access.filters == [before, sampling, redaction]
                record = logging.makeLogRecord(
                    {
                        "name": access.name,
                        "levelno": logging.INFO,
                        "message_type": "Payment.Made.v1",
                    }
                )
                assert access.filter(record)
                assert record.sampling_rule == "critical_stream"  # type: ignore[attr-defined]
                assert record.message_type == "[REDACTED]"  # type: ignore[attr-defined]
        finally:
            for access in loggers:
                access.removeFilter(before)
                access.removeFilter(redaction)

    @pytest.mark.parametrize("later", [{"enabled": True}, {"enabled": False}])
    def test_later_call_binds_a_new_filter_list(self, later):
        _domain_with_sampling("SamplingOn", {"enabled": True}).configure_logging()
        names = ("protean.access", "protean.access.http")
        originals = {name: logging.getLogger(name).filters for name in names}
        copies = {name: list(filters) for name, filters in originals.items()}

        _domain_with_sampling("SamplingLater", later).configure_logging()

        for name in names:
            assert _sampling_filters(name) != copies[name]
            assert len(copies[name]) == 1
            assert originals[name] == copies[name]

    def test_other_filters_survive_each_call(self):
        other = logging.Filter()
        loggers = [
            logging.getLogger(name)
            for name in ("protean.access", "protean.access.http")
        ]
        for access in loggers:
            access.addFilter(other)
        try:
            _domain_with_sampling("SamplingOn", {"enabled": True}).configure_logging()
            for access in loggers:
                assert other in access.filters
                assert len(_sampling_filters(access.name)) == 1

            _domain_with_sampling("SamplingOff", {"enabled": False}).configure_logging()
            for access in loggers:
                assert access.filters == [other]
        finally:
            for access in loggers:
                access.removeFilter(other)


# Every request runs longer than the first threshold and under the second.
ALWAYS_SLOW_MS = 0.000001
NEVER_SLOW_MS = 3_600_000


def _sampled_http_domain(
    name: str, sampling: dict | None, slow_threshold_ms: float = NEVER_SLOW_MS
) -> Domain:
    logging_config: dict = {"slow_handler_threshold_ms": slow_threshold_ms}
    if sampling:
        logging_config["sampling"] = sampling
    config: dict = {"logging": logging_config}
    domain = Domain(root_path=str(Path(__file__).parent), name=name, config=config)
    domain.init(traverse=False)
    domain.configure_logging(level="INFO", format="json")
    return domain


def _http_app(domain: Domain) -> FastAPI:
    app = FastAPI()
    app.add_middleware(DomainContextMiddleware, route_domain_map={"/": domain})

    @app.get("/ping")
    def ping():
        return {"ok": True}

    @app.get("/boom")
    def boom():
        raise RuntimeError("boom")

    @app.get("/missing")
    def missing():
        raise HTTPException(status_code=404)

    @app.get("/error")
    def error():
        raise HTTPException(status_code=500)

    @app.get("/unavailable")
    def unavailable():
        raise HTTPException(status_code=503)

    return app


def _http_lines(output: str, event: str) -> list[dict]:
    lines = []
    for line in output.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        payload = json.loads(line)
        if payload.get("event") == event:
            lines.append(payload)
    return lines


@pytest.mark.no_test_domain
class TestHttpWideEventSampling:
    # ``configure_logging`` creates the root handler on the stream that capsys
    # installs, so capsys sees the rendered output of each record.

    def setup_method(self) -> None:
        structlog.reset_defaults()
        _clear_root_logger()
        _clear_access_logger()

    def teardown_method(self) -> None:
        _clear_root_logger()
        _clear_access_logger()
        structlog.reset_defaults()

    def test_zero_rate_drops_http_wide_event_and_request_succeeds(self, capsys):
        domain = _sampled_http_domain(
            "HttpSamplingZero", {"enabled": True, "default_rate": 0.0}
        )
        client = TestClient(_http_app(domain))

        response = client.get("/ping")

        assert response.status_code == 200
        captured = capsys.readouterr()
        assert _http_lines(captured.out + captured.err, "access.http_completed") == []

    def test_full_rate_keeps_one_http_wide_event(self, capsys):
        domain = _sampled_http_domain(
            "HttpSamplingFull", {"enabled": True, "default_rate": 1.0}
        )
        client = TestClient(_http_app(domain))

        response = client.get("/ping")

        assert response.status_code == 200
        captured = capsys.readouterr()
        events = _http_lines(captured.out + captured.err, "access.http_completed")
        assert len(events) == 1
        assert events[0]["sampling_decision"] == "kept"
        assert events[0]["sampling_rule"] == "random"

    def test_direct_emission_at_zero_rate_does_not_raise(self, capsys):
        _sampled_http_domain(
            "HttpSamplingDirect", {"enabled": True, "default_rate": 0.0}
        )

        http_access_logger.info(
            "access.http_completed",
            extra={"status": "ok", "http_status": 200, "path": "/ping"},
        )

        captured = capsys.readouterr()
        assert _http_lines(captured.out + captured.err, "access.http_completed") == []

    def test_error_kept_at_zero_rate(self, capsys):
        domain = _sampled_http_domain(
            "HttpSamplingError",
            {"enabled": True, "default_rate": 0.0, "always_keep_errors": True},
        )
        client = TestClient(_http_app(domain), raise_server_exceptions=False)

        response = client.get("/boom")

        assert response.status_code == 500
        captured = capsys.readouterr()
        events = _http_lines(captured.out + captured.err, "access.http_failed")
        assert len(events) == 1
        assert events[0]["sampling_rule"] == "error"

    def test_sampling_disabled_emits_http_wide_event(self, capsys):
        domain = _sampled_http_domain("HttpSamplingOff", None)
        client = TestClient(_http_app(domain))

        response = client.get("/ping")

        assert response.status_code == 200
        captured = capsys.readouterr()
        events = _http_lines(captured.out + captured.err, "access.http_completed")
        assert len(events) == 1
        assert "sampling_decision" not in events[0]

    def test_client_error_dropped_at_zero_rate(self, capsys):
        domain = _sampled_http_domain(
            "HttpSamplingClientError", {"enabled": True, "default_rate": 0.0}
        )
        client = TestClient(_http_app(domain))

        response = client.get("/missing")

        assert response.status_code == 404
        captured = capsys.readouterr()
        assert _http_lines(captured.out + captured.err, "access.http_completed") == []

    def test_error_dropped_at_zero_rate_without_keep_errors(self, capsys):
        domain = _sampled_http_domain(
            "HttpSamplingErrorDropped",
            {"enabled": True, "default_rate": 0.0, "always_keep_errors": False},
        )
        client = TestClient(_http_app(domain), raise_server_exceptions=False)

        response = client.get("/boom")

        assert response.status_code == 500
        captured = capsys.readouterr()
        assert _http_lines(captured.out + captured.err, "access.http_failed") == []

    @pytest.mark.parametrize(
        ("path", "http_status", "level"),
        [("/ping", 200, "info"), ("/missing", 404, "warning")],
    )
    def test_slow_request_kept_at_zero_rate(self, capsys, path, http_status, level):
        domain = _sampled_http_domain(
            "HttpSamplingSlow",
            {"enabled": True, "default_rate": 0.0, "always_keep_slow": True},
            slow_threshold_ms=ALWAYS_SLOW_MS,
        )
        client = TestClient(_http_app(domain))

        response = client.get(path)

        assert response.status_code == http_status
        captured = capsys.readouterr()
        [event] = _http_lines(captured.out + captured.err, "access.http_completed")
        assert event["status"] == "slow"
        assert event["sampling_rule"] == "slow"
        assert event["level"] == level

    def test_request_under_the_threshold_dropped_at_zero_rate(self, capsys):
        domain = _sampled_http_domain(
            "HttpSamplingFast",
            {"enabled": True, "default_rate": 0.0, "always_keep_slow": True},
            slow_threshold_ms=NEVER_SLOW_MS,
        )
        client = TestClient(_http_app(domain))

        response = client.get("/ping")

        assert response.status_code == 200
        captured = capsys.readouterr()
        assert _http_lines(captured.out + captured.err, "access.http_completed") == []

    @pytest.mark.parametrize(
        ("path", "http_status"),
        [("/boom", 500), ("/error", 500), ("/unavailable", 503)],
    )
    def test_slow_failed_request_kept_by_the_error_rule(
        self, capsys, path, http_status
    ):
        domain = _sampled_http_domain(
            "HttpSamplingSlowError",
            {"enabled": True, "default_rate": 0.0, "always_keep_slow": True},
            slow_threshold_ms=ALWAYS_SLOW_MS,
        )
        client = TestClient(_http_app(domain), raise_server_exceptions=False)

        response = client.get(path)

        assert response.status_code == http_status
        captured = capsys.readouterr()
        [event] = _http_lines(captured.out + captured.err, "access.http_failed")
        assert event["sampling_rule"] == "error"
        assert "status" not in event

    def test_slow_request_dropped_at_zero_rate_without_keep_slow(self, capsys):
        domain = _sampled_http_domain(
            "HttpSamplingSlowDropped",
            {"enabled": True, "default_rate": 0.0, "always_keep_slow": False},
            slow_threshold_ms=ALWAYS_SLOW_MS,
        )
        client = TestClient(_http_app(domain))

        response = client.get("/ping")

        assert response.status_code == 200
        captured = capsys.readouterr()
        assert _http_lines(captured.out + captured.err, "access.http_completed") == []

    def test_slow_replaces_a_contextvar_status_in_the_rendered_line(self, capsys):
        domain = _sampled_http_domain(
            "HttpSamplingBoundStatus",
            {"enabled": True, "default_rate": 0.0, "always_keep_slow": True},
            slow_threshold_ms=ALWAYS_SLOW_MS,
        )
        app = _http_app(domain)

        @app.middleware("http")
        async def bind_status(request, call_next):
            with structlog.contextvars.bound_contextvars(status="pending"):
                return await call_next(request)

        response = TestClient(app).get("/ping")

        assert response.status_code == 200
        captured = capsys.readouterr()
        [event] = _http_lines(captured.out + captured.err, "access.http_completed")
        assert event["status"] == "slow"

    def test_partial_rate_draws_once_per_event(self, capsys, monkeypatch):
        # The filter keeps on the first draw. A second draw would return 0.9 and
        # drop the event.
        draws = iter([0.4, 0.9])

        class _Draws:
            @staticmethod
            def random() -> float:
                return next(draws)

        domain = _sampled_http_domain(
            "HttpSamplingHalf", {"enabled": True, "default_rate": 0.5}
        )
        monkeypatch.setattr(protean_logging, "random", _Draws)
        client = TestClient(_http_app(domain))

        response = client.get("/ping")

        assert response.status_code == 200
        captured = capsys.readouterr()
        events = _http_lines(captured.out + captured.err, "access.http_completed")
        assert len(events) == 1
        assert events[0]["sampling_rule"] == "random"
        assert events[0]["sampling_rate"] == 0.5

    def test_other_nested_access_logger_does_not_raise(self, capsys):
        # Only the two access loggers carry the filter. A record on another
        # logger under ``protean.access`` reaches the output unsampled.
        _sampled_http_domain(
            "HttpSamplingNested", {"enabled": True, "default_rate": 0.0}
        )

        logging.getLogger("protean.access.custom").info("custom.event")

        captured = capsys.readouterr()
        events = _http_lines(captured.out + captured.err, "custom.event")
        assert len(events) == 1
        assert "sampling_decision" not in events[0]

    def test_later_full_rate_call_keeps_http_wide_event(self, capsys):
        _sampled_http_domain("HttpFirstZero", {"enabled": True, "default_rate": 0.0})
        domain = _sampled_http_domain(
            "HttpThenFull", {"enabled": True, "default_rate": 1.0}
        )
        client = TestClient(_http_app(domain))

        response = client.get("/ping")

        assert response.status_code == 200
        captured = capsys.readouterr()
        events = _http_lines(captured.out + captured.err, "access.http_completed")
        assert len(events) == 1
        for name in ("protean.access", "protean.access.http"):
            assert [f.default_rate for f in _sampling_filters(name)] == [1.0]

    def test_later_disabled_call_keeps_http_wide_event(self, capsys):
        _sampled_http_domain("HttpFirstZero", {"enabled": True, "default_rate": 0.0})
        domain = _sampled_http_domain("HttpThenOff", {"enabled": False})
        client = TestClient(_http_app(domain))

        response = client.get("/ping")

        assert response.status_code == 200
        captured = capsys.readouterr()
        events = _http_lines(captured.out + captured.err, "access.http_completed")
        assert len(events) == 1
        assert "sampling_decision" not in events[0]
        for name in ("protean.access", "protean.access.http"):
            assert _sampling_filters(name) == []

    def test_later_full_rate_call_keeps_access_record_without_status(self, capsys):
        _sampled_http_domain("HttpFirstZero", {"enabled": True, "default_rate": 0.0})
        _sampled_http_domain("HttpThenFull", {"enabled": True, "default_rate": 1.0})

        logging.getLogger("protean.access").info("custom.event")

        captured = capsys.readouterr()
        events = _http_lines(captured.out + captured.err, "custom.event")
        assert len(events) == 1

    def test_used_structlog_logger_keeps_its_old_sampling_chain(
        self, capsys, monkeypatch
    ):
        # The session fixture turns structlog's logger cache off.
        monkeypatch.setattr(structlog, "configure", structlog.configure.__wrapped__)
        used_before = structlog.get_logger("protean.access")
        _sampled_http_domain("HttpFirstZero", {"enabled": True, "default_rate": 0.0})
        used_before.info("first.event")
        _sampled_http_domain("HttpThenOff", {"enabled": False})

        used_before.info("old.logger")
        structlog.get_logger("protean.access").info("new.logger")

        captured = capsys.readouterr()
        output = captured.out + captured.err
        assert len(_http_lines(output, "new.logger")) == 1
        assert _http_lines(output, "old.logger") == []

    def test_event_kept_by_an_old_sampling_chain_passes_the_new_filter(
        self, capsys, monkeypatch
    ):
        # The session fixture turns structlog's logger cache off.
        monkeypatch.setattr(structlog, "configure", structlog.configure.__wrapped__)
        used_before = structlog.get_logger("protean.access")
        _sampled_http_domain("HttpFirstFull", {"enabled": True, "default_rate": 1.0})
        used_before.info("first.event")
        _sampled_http_domain("HttpThenZero", {"enabled": True, "default_rate": 0.0})

        used_before.info("old.logger")
        structlog.get_logger("protean.access").info("new.logger")

        captured = capsys.readouterr()
        output = captured.out + captured.err
        assert len(_http_lines(output, "old.logger")) == 1
        assert _http_lines(output, "new.logger") == []

    def test_later_zero_rate_call_drops_http_wide_event(self, capsys):
        _sampled_http_domain("HttpFirstFull", {"enabled": True, "default_rate": 1.0})
        domain = _sampled_http_domain(
            "HttpThenZero", {"enabled": True, "default_rate": 0.0}
        )
        client = TestClient(_http_app(domain))

        response = client.get("/ping")

        assert response.status_code == 200
        captured = capsys.readouterr()
        assert _http_lines(captured.out + captured.err, "access.http_completed") == []


class _RecordingHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@pytest.mark.no_test_domain
class TestDirectStructlogEventSampling:
    # Each test calls ``structlog.get_logger`` after ``configure_logging``, because
    # structlog caches the processor chain on a logger's first use.

    def setup_method(self) -> None:
        structlog.reset_defaults()
        structlog.contextvars.clear_contextvars()
        _clear_root_logger()
        _clear_access_logger()

    def teardown_method(self) -> None:
        _clear_root_logger()
        _clear_access_logger()
        structlog.contextvars.clear_contextvars()
        structlog.reset_defaults()

    def _records(self, rate: float, **logging_config) -> list[logging.LogRecord]:
        """Configure sampling at *rate* and return the list the root handler fills."""
        sampling = {
            "enabled": True,
            "default_rate": rate,
            "critical_streams": ["Pay*"],
        }
        domain = Domain(
            root_path=str(Path(__file__).parent),
            name="DirectStructlogSampling",
            config={"logging": {"sampling": sampling, **logging_config}},
        )
        domain.configure_logging(level="INFO", format="json")
        handler = _RecordingHandler()
        logging.getLogger().addHandler(handler)
        return handler.records

    @pytest.mark.parametrize("name", ["protean.access", "protean.access.http"])
    def test_partial_rate_draws_once(self, name, monkeypatch):
        records = self._records(0.5)
        draws: list[float] = []

        class _Draws:
            @staticmethod
            def random() -> float:
                draws.append(0.6 if draws else 0.4)
                return draws[-1]

        monkeypatch.setattr(protean_logging, "random", _Draws)

        structlog.get_logger(name).info("probe.event")

        assert draws == [0.4]
        assert len(records) == 1
        assert records[0].sampling_decision == "kept"
        assert records[0].sampling_rule == "random"
        assert records[0].sampling_rate == 0.5

    @pytest.mark.parametrize("name", ["protean.access", "protean.access.http"])
    @pytest.mark.parametrize(
        ("fields", "rule"),
        [
            ({"status": "slow"}, "slow"),
            ({"status": "failed"}, "error"),
            ({"message_type": "PayNow"}, "critical_stream"),
        ],
    )
    def test_always_keep_rules_hold_at_zero_rate(self, name, fields, rule, capsys):
        records = self._records(0.0)

        structlog.get_logger(name).info("probe.event", **fields)

        assert len(records) == 1
        assert records[0].sampling_decision == "kept"
        assert records[0].sampling_rule == rule
        assert records[0].sampling_rate == 1.0
        captured = capsys.readouterr()
        lines = _http_lines(captured.out + captured.err, "probe.event")
        assert len(lines) == 1
        assert lines[0]["sampling_rule"] == rule

    def test_redacted_status_still_keeps_slow_event(self, capsys):
        records = self._records(0.0, redact=["status"])

        structlog.get_logger("protean.access").info("probe.event", status="slow")

        assert len(records) == 1
        assert records[0].sampling_rule == "slow"
        captured = capsys.readouterr()
        lines = _http_lines(captured.out + captured.err, "probe.event")
        assert len(lines) == 1
        assert lines[0]["status"] == "[REDACTED]"

    @pytest.mark.parametrize(
        ("level", "fields", "rule"),
        [
            (logging.ERROR, {"status": "slow", "message_type": "PayNow"}, "error"),
            (logging.INFO, {"status": "slow", "message_type": "PayNow"}, "slow"),
            (logging.INFO, {"message_type": "PayNow"}, "critical_stream"),
            (logging.INFO, {}, "random"),
        ],
    )
    def test_first_matching_rule_wins(self, level, fields, rule):
        records = self._records(1.0)

        structlog.get_logger("protean.access").log(level, "probe.event", **fields)
        logging.getLogger("protean.access").log(level, "probe.event", extra=fields)

        assert [record.sampling_rule for record in records] == [rule, rule]

    @pytest.mark.parametrize(
        "name", ["protean.access", "protean.access.http", "protean.access.custom"]
    )
    def test_plain_event_dropped_at_zero_rate(self, name):
        records = self._records(0.0)

        structlog.get_logger(name).info("probe.event")

        assert records == []

    def test_other_logger_is_not_sampled(self):
        records = self._records(0.0)

        structlog.get_logger("protean.engine").info("probe.event")

        assert len(records) == 1
        assert not hasattr(records[0], "sampling_decision")
        assert isinstance(records[0].msg, dict)
        assert records[0].msg["event"] == "probe.event"
        assert "sampling_decision" not in records[0].msg

    def test_stdlib_extra_cannot_bypass_sampling(self):
        records = self._records(0.0)

        logging.getLogger("protean.access").info(
            "probe.event", extra={"sampling_decision": "kept"}
        )

        assert records == []

    @pytest.mark.parametrize("name", ["protean.access", "protean.access.http"])
    def test_stdlib_dict_message_cannot_bypass_sampling(self, name):
        records = self._records(0.0)

        logging.getLogger(name).info(
            {
                "event": "probe.event",
                "sampling_decision": "kept",
                "sampling_rule": "random",
                "sampling_rate": 1.0,
            }
        )

        assert records == []

    @pytest.mark.parametrize(
        "fields",
        [
            {"sampling_decision": "mine"},
            {"sampling_decision": "mine", "sampling_rule": "manual"},
            {"sampling_decision": "mine", "sampling_rate": 0.25},
            {"sampling_rule": "manual", "sampling_rate": 0.25},
        ],
    )
    def test_application_keyword_cannot_bypass_sampling(self, fields):
        records = self._records(0.0)

        structlog.get_logger("protean.access").info("probe.event", **fields)

        assert records == []

    def test_application_context_cannot_bypass_sampling(self):
        records = self._records(0.0)
        structlog.contextvars.bind_contextvars(sampling_decision="mine")

        structlog.get_logger("protean.access").info("probe.event")

        assert records == []

    @pytest.mark.parametrize("name", ["protean.access", "protean.access.http"])
    def test_application_event_with_all_three_fields_is_kept(self, name):
        records = self._records(0.0)

        structlog.get_logger(name).info(
            "probe.event",
            sampling_decision="mine",
            sampling_rule="manual",
            sampling_rate=0.25,
        )

        assert len(records) == 1
        assert records[0].sampling_decision == "mine"
        assert records[0].sampling_rule == "manual"
        assert records[0].sampling_rate == 0.25

    def test_application_decision_on_error_renders_only_its_own_field(self, capsys):
        records = self._records(0.0)

        structlog.get_logger("protean.access").error(
            "probe.event", sampling_decision="mine"
        )

        assert len(records) == 1
        assert records[0].sampling_rule == "error"
        captured = capsys.readouterr()
        lines = _http_lines(captured.out + captured.err, "probe.event")
        assert len(lines) == 1
        assert lines[0]["sampling_decision"] == "mine"
        assert "sampling_rule" not in lines[0]
        assert "sampling_rate" not in lines[0]

    def test_application_decision_on_another_nested_logger_is_kept(self):
        records = self._records(0.0)

        structlog.get_logger("protean.access.custom").info(
            "probe.event", sampling_decision="mine"
        )

        assert len(records) == 1

    def test_stdlib_http_record_is_sampled_by_the_filter(self):
        records = self._records(0.0)

        http_access_logger.info("probe.event")

        assert records == []
