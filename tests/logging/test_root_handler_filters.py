"""Protean's logging filters run for records from child loggers.

A filter on a logger runs only for records logged on that logger. Records
from ``logging.getLogger("ordering.x")`` propagate to the root logger's
handlers without passing the root logger's own filters. Protean therefore
attaches its correlation, OTel and redaction filters to each root handler as
well as to the root logger.
"""

import io
import json
import logging
import logging.handlers
import multiprocessing
import queue
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any
from unittest.mock import patch

import pytest
import structlog
from opentelemetry.sdk.trace import TracerProvider as SDKTracerProvider

from protean.domain import Domain
from protean.integrations.logging import (
    OTelTraceContextFilter,
    ProteanCorrelationFilter,
    ProteanRedactionFilter,
)
from protean.server.supervisor import _build_queue_listener, _install_worker_log_queue
from protean.utils.eventing import DomainMeta, Message, MessageHeaders, Metadata
from protean.utils.globals import g
from protean.utils.logging import (
    _build_processor_formatter,
    _install_root_filter,
    _move_redaction_filter_last,
    configure_logging,
    get_logger,
)

CHILD_LOGGER = "ordering.x"


class _Recorder(logging.Handler):
    def __init__(self, records: list[logging.LogRecord]) -> None:
        super().__init__(level=logging.DEBUG)
        self.records = records

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def _dict_config(records: list[logging.LogRecord]) -> dict[str, Any]:
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "handlers": {"rec": {"()": lambda: _Recorder(records)}},
        "root": {"handlers": ["rec"], "level": "DEBUG"},
    }


def _record_root_handler(records: list[logging.LogRecord]) -> None:
    """Keep what the installed console handler emits, filters applied first."""
    handlers = logging.getLogger().handlers
    assert handlers
    console = handlers[0]
    console.emit = records.append  # type: ignore[method-assign]


def _log_on_child(**extra: Any) -> None:
    child = logging.getLogger(CHILD_LOGGER)
    child.setLevel(logging.DEBUG)
    child.info("hello", extra=extra or None)


def _set_message_context() -> None:
    g.message_in_context = Message(
        data={},
        metadata=Metadata(
            headers=MessageHeaders(id="msg-1", type="Test.Thing.v1"),
            domain=DomainMeta(kind="COMMAND", correlation_id="c-1", causation_id="k-1"),
        ),
    )


def _count(target: logging.Filterer, cls: type) -> int:
    return sum(isinstance(f, cls) for f in target.filters)


@pytest.fixture
def telemetry_domain(test_domain: Domain) -> Domain:
    test_domain.config["telemetry"] = {"enabled": True}
    return test_domain


class TestInstallRootFilter:
    def test_adds_to_root_and_each_handler(self):
        root = logging.getLogger()
        root.filters = []
        first, second = _Recorder([]), _Recorder([])
        root.handlers = [first, second]

        _install_root_filter(ProteanCorrelationFilter())

        assert _count(root, ProteanCorrelationFilter) == 1
        assert _count(first, ProteanCorrelationFilter) == 1
        assert _count(second, ProteanCorrelationFilter) == 1

    def test_skips_target_that_already_has_the_class(self):
        root = logging.getLogger()
        handler = _Recorder([])
        existing = ProteanCorrelationFilter()
        root.filters = [existing]
        handler.addFilter(existing)
        root.handlers = [handler]

        _install_root_filter(ProteanCorrelationFilter())

        assert root.filters == [existing]
        assert handler.filters == [existing]

    def test_adds_to_handler_lacking_it_when_root_has_it(self):
        root = logging.getLogger()
        existing = ProteanCorrelationFilter()
        root.filters = [existing]
        handler = _Recorder([])
        root.handlers = [handler]

        _install_root_filter(ProteanCorrelationFilter())

        assert root.filters == [existing]
        assert _count(handler, ProteanCorrelationFilter) == 1

    def test_without_handlers_only_root_gets_it(self):
        root = logging.getLogger()
        root.filters = []
        root.handlers = []

        _install_root_filter(ProteanCorrelationFilter())

        assert _count(root, ProteanCorrelationFilter) == 1
        assert root.handlers == []


class TestCorrelationOnChildLoggerRecords:
    def test_dict_config_path(self, test_domain):
        records: list[logging.LogRecord] = []
        test_domain.configure_logging(dict_config=_dict_config(records))
        _set_message_context()
        try:
            _log_on_child()
        finally:
            g.pop("message_in_context", None)

        assert records
        assert records[-1].correlation_id == "c-1"  # type: ignore[attr-defined]
        assert records[-1].causation_id == "k-1"  # type: ignore[attr-defined]

    def test_default_path(self, test_domain):
        records: list[logging.LogRecord] = []
        test_domain.configure_logging(level="DEBUG", format="json")
        _record_root_handler(records)
        _set_message_context()
        try:
            _log_on_child()
        finally:
            g.pop("message_in_context", None)

        assert records
        assert records[-1].correlation_id == "c-1"  # type: ignore[attr-defined]
        assert records[-1].causation_id == "k-1"  # type: ignore[attr-defined]

    @pytest.mark.no_test_domain
    def test_outside_any_context_sets_empty_ids(self):
        records: list[logging.LogRecord] = []
        with patch.dict("os.environ", {}, clear=True):
            configure_logging(dict_config=_dict_config(records))
        _log_on_child()

        assert records
        assert records[-1].correlation_id == ""  # type: ignore[attr-defined]
        assert records[-1].causation_id == ""  # type: ignore[attr-defined]


class TestRedactionOnChildLoggerRecords:
    def test_domain_entry(self, test_domain):
        test_domain.config["logging"] = {"redact": ["password"]}
        records: list[logging.LogRecord] = []
        test_domain.configure_logging(level="DEBUG", format="json")
        _record_root_handler(records)
        _log_on_child(password="s3cret")

        assert records
        assert records[-1].password == "[REDACTED]"  # type: ignore[attr-defined]

    def test_util_entry_default_path(self):
        records: list[logging.LogRecord] = []
        with patch.dict("os.environ", {}, clear=True):
            configure_logging(level="DEBUG", format="json", redact=["password"])
        _record_root_handler(records)
        _log_on_child(password="s3cret")

        assert records
        assert records[-1].password == "[REDACTED]"  # type: ignore[attr-defined]

    def test_util_entry_dict_config_path(self):
        records: list[logging.LogRecord] = []
        with patch.dict("os.environ", {}, clear=True):
            configure_logging(dict_config=_dict_config(records), redact=["password"])
        _log_on_child(password="s3cret")

        assert records
        assert records[-1].password == "[REDACTED]"  # type: ignore[attr-defined]

    def test_no_redaction_filter_on_handlers_without_redact(self):
        records: list[logging.LogRecord] = []
        with patch.dict("os.environ", {}, clear=True):
            configure_logging(dict_config=_dict_config(records))
        _log_on_child(password="s3cret")

        assert records
        assert records[-1].password == "s3cret"  # type: ignore[attr-defined]
        for handler in logging.getLogger().handlers:
            assert _count(handler, ProteanRedactionFilter) == 0

    def test_filter_declared_in_dict_config_masks_get_logger_event(self, test_domain):
        records: list[logging.LogRecord] = []
        config = _dict_config(records)
        config["filters"] = {
            "red": {"()": lambda: ProteanRedactionFilter(["correlation_id"])}
        }
        config["root"]["filters"] = ["red"]
        with patch.dict("os.environ", {}, clear=True):
            configure_logging(dict_config=config)

        with test_domain.domain_context():
            g.correlation_id = "secret-corr-123"
            get_logger(CHILD_LOGGER).info("order.placed")

        assert records
        assert records[-1].msg["correlation_id"] == "[REDACTED]"  # type: ignore[index]


class TestOTelOnChildLoggerRecords:
    def test_telemetry_enabled_adds_trace_fields(self, telemetry_domain):
        telemetry_domain.configure_logging(level="DEBUG", format="json")
        records: list[logging.LogRecord] = []
        _record_root_handler(records)
        tracer = SDKTracerProvider().get_tracer("test")
        with tracer.start_as_current_span("child-log") as span:
            _log_on_child()
        context = span.get_span_context()

        assert records
        assert records[-1].trace_id == f"{context.trace_id:032x}"  # type: ignore[attr-defined]
        assert records[-1].span_id == f"{context.span_id:016x}"  # type: ignore[attr-defined]
        assert records[-1].trace_flags == int(context.trace_flags)  # type: ignore[attr-defined]

    def test_telemetry_disabled_installs_no_otel_filter(self, test_domain):
        test_domain.configure_logging(level="DEBUG", format="json")

        root = logging.getLogger()
        assert root.handlers
        assert _count(root, OTelTraceContextFilter) == 0
        for handler in root.handlers:
            assert _count(handler, OTelTraceContextFilter) == 0


class TestRepeatedConfigure:
    def test_default_path_twice(self, telemetry_domain):
        telemetry_domain.config["logging"] = {"redact": ["password"]}
        telemetry_domain.configure_logging(level="DEBUG", format="json")
        telemetry_domain.configure_logging(level="DEBUG", format="json")

        root = logging.getLogger()
        assert root.handlers
        for target in [root, *root.handlers]:
            assert _count(target, ProteanCorrelationFilter) == 1
            assert _count(target, OTelTraceContextFilter) == 1
            assert _count(target, ProteanRedactionFilter) == 1

    def test_dict_config_path_twice(self, telemetry_domain):
        records: list[logging.LogRecord] = []
        config = _dict_config(records)
        telemetry_domain.configure_logging(dict_config=config, redact=["password"])
        telemetry_domain.configure_logging(dict_config=config, redact=["password"])

        root = logging.getLogger()
        assert root.handlers
        for target in [root, *root.handlers]:
            assert _count(target, ProteanCorrelationFilter) == 1
            assert _count(target, OTelTraceContextFilter) == 1
            assert _count(target, ProteanRedactionFilter) == 1

        _log_on_child(password="s3cret")

        assert records
        assert records[-1].password == "[REDACTED]"  # type: ignore[attr-defined]


class TestMultiWorkerQueuePath:
    def test_worker_queue_handler_gets_the_protean_filters(self, test_domain):
        test_domain.config["logging"] = {"redact": ["password"]}
        test_domain.configure_logging(level="DEBUG", format="json")
        user_filter = logging.Filter("only-this")
        logging.getLogger().addFilter(user_filter)
        log_queue: queue.Queue[logging.LogRecord] = queue.Queue()

        _install_worker_log_queue(log_queue)  # type: ignore[arg-type]

        handlers = logging.getLogger().handlers
        assert len(handlers) == 1
        queue_handler = handlers[0]
        assert isinstance(queue_handler, logging.handlers.QueueHandler)
        assert _count(queue_handler, ProteanCorrelationFilter) == 1
        assert _count(queue_handler, ProteanRedactionFilter) == 1
        assert user_filter not in queue_handler.filters

    def test_worker_child_record_carries_ids_and_masking(self, test_domain):
        test_domain.config["logging"] = {"redact": ["password"]}
        test_domain.configure_logging(level="DEBUG", format="json")
        log_queue: queue.Queue[logging.LogRecord] = queue.Queue()
        _install_worker_log_queue(log_queue)  # type: ignore[arg-type]

        _set_message_context()
        try:
            _log_on_child(password="s3cret")
        finally:
            g.pop("message_in_context", None)

        record = log_queue.get_nowait()
        assert record.correlation_id == "c-1"  # type: ignore[attr-defined]
        assert record.causation_id == "k-1"  # type: ignore[attr-defined]
        assert record.password == "[REDACTED]"  # type: ignore[attr-defined]

    def test_listener_keeps_the_ids_a_worker_set(self, test_domain):
        test_domain.configure_logging(level="DEBUG", format="json")
        records: list[logging.LogRecord] = []
        _record_root_handler(records)
        log_queue: queue.Queue[logging.LogRecord] = queue.Queue()
        record = logging.LogRecord(
            CHILD_LOGGER, logging.INFO, __file__, 1, "from worker", None, None
        )
        record.correlation_id = "c-worker"
        record.causation_id = "k-worker"

        listener = _build_queue_listener(log_queue)  # type: ignore[arg-type]
        listener.start()
        log_queue.put(record)
        listener.stop()

        assert records
        assert records[-1].correlation_id == "c-worker"  # type: ignore[attr-defined]
        assert records[-1].causation_id == "k-worker"  # type: ignore[attr-defined]

    def test_listener_still_runs_other_handler_filters(self, test_domain):
        test_domain.configure_logging(level="DEBUG", format="json")
        records: list[logging.LogRecord] = []
        _record_root_handler(records)
        logging.getLogger().handlers[0].addFilter(logging.Filter("elsewhere"))
        log_queue: queue.Queue[logging.LogRecord] = queue.Queue()
        record = logging.LogRecord(
            CHILD_LOGGER, logging.INFO, __file__, 1, "from worker", None, None
        )

        listener = _build_queue_listener(log_queue)  # type: ignore[arg-type]
        listener.start()
        log_queue.put(record)
        listener.stop()

        assert records == []

    def test_listener_respects_handler_level(self, test_domain):
        test_domain.configure_logging(level="DEBUG", format="json")
        records: list[logging.LogRecord] = []
        _record_root_handler(records)
        logging.getLogger().handlers[0].setLevel(logging.ERROR)
        log_queue: queue.Queue[logging.LogRecord] = queue.Queue()
        record = logging.LogRecord(
            CHILD_LOGGER, logging.INFO, __file__, 1, "from worker", None, None
        )

        listener = _build_queue_listener(log_queue)  # type: ignore[arg-type]
        listener.start()
        log_queue.put(record)
        listener.stop()

        assert records == []

    def test_listener_calls_handler_handle(self, test_domain):
        test_domain.configure_logging(level="DEBUG", format="json")
        handled: list[logging.LogRecord] = []

        class _Overriding(_Recorder):
            def handle(self, record: logging.LogRecord) -> bool:
                handled.append(record)
                return super().handle(record)

        root = logging.getLogger()
        custom = _Overriding([])
        root.addHandler(custom)
        _install_root_filter(ProteanCorrelationFilter())
        log_queue: queue.Queue[logging.LogRecord] = queue.Queue()
        record = logging.LogRecord(
            CHILD_LOGGER, logging.INFO, __file__, 1, "from worker", None, None
        )
        record.correlation_id = "c-worker"
        record.causation_id = "k-worker"

        listener = _build_queue_listener(log_queue)  # type: ignore[arg-type]
        listener.start()
        log_queue.put(record)
        listener.stop()

        assert len(handled) == 1
        assert custom.records[-1].correlation_id == "c-worker"  # type: ignore[attr-defined]

    def test_listener_keeps_the_trace_ids_a_worker_set(self, telemetry_domain):
        telemetry_domain.configure_logging(level="DEBUG", format="json")
        records: list[logging.LogRecord] = []
        _record_root_handler(records)
        log_queue: queue.Queue[logging.LogRecord] = queue.Queue()
        record = logging.LogRecord(
            CHILD_LOGGER, logging.INFO, __file__, 1, "from worker", None, None
        )
        record.correlation_id = "c-worker"
        record.causation_id = "k-worker"
        record.trace_id = "t-worker"
        record.span_id = "s-worker"
        record.trace_flags = 1

        listener = _build_queue_listener(log_queue)  # type: ignore[arg-type]
        listener.start()
        log_queue.put(record)
        listener.stop()

        assert records
        assert records[-1].trace_id == "t-worker"  # type: ignore[attr-defined]
        assert records[-1].span_id == "s-worker"  # type: ignore[attr-defined]
        assert records[-1].trace_flags == 1  # type: ignore[attr-defined]

    def test_listener_fills_ids_on_a_record_without_them(self, telemetry_domain):
        telemetry_domain.configure_logging(level="DEBUG", format="json")
        records: list[logging.LogRecord] = []
        _record_root_handler(records)
        log_queue: queue.Queue[logging.LogRecord] = queue.Queue()
        record = logging.LogRecord(
            CHILD_LOGGER, logging.INFO, __file__, 1, "from worker", None, None
        )

        listener = _build_queue_listener(log_queue)  # type: ignore[arg-type]
        listener.start()
        log_queue.put(record)
        listener.stop()

        assert records
        assert records[-1].correlation_id == ""  # type: ignore[attr-defined]
        assert records[-1].causation_id == ""  # type: ignore[attr-defined]
        assert records[-1].trace_id == ""  # type: ignore[attr-defined]
        assert records[-1].span_id == ""  # type: ignore[attr-defined]
        assert records[-1].trace_flags == 0  # type: ignore[attr-defined]

    def _queued_child_record(
        self, domain: Domain, log_queue: "queue.Queue[logging.LogRecord]"
    ) -> logging.LogRecord:
        with domain.domain_context():
            g.correlation_id = "secret-corr-123"
            g.causation_id = "secret-caus-456"
            _log_on_child()
        return log_queue.get_nowait()

    def test_two_dict_config_calls_mask_both_keys(self, test_domain):
        test_domain.config["telemetry"] = {"enabled": False}
        test_domain.config["logging"] = {}
        config = _dict_config([])
        test_domain.configure_logging(dict_config=config, redact=["correlation_id"])
        test_domain.configure_logging(dict_config=config, redact=["causation_id"])
        log_queue: queue.Queue[logging.LogRecord] = queue.Queue()

        _install_worker_log_queue(log_queue)  # type: ignore[arg-type]

        queue_handler = logging.getLogger().handlers[0]
        assert _count(queue_handler, ProteanRedactionFilter) == 2
        _assert_redaction_runs_last()
        record = self._queued_child_record(test_domain, log_queue)
        assert record.correlation_id == "[REDACTED]"  # type: ignore[attr-defined]
        assert record.causation_id == "[REDACTED]"  # type: ignore[attr-defined]

    def test_two_redaction_filters_declared_on_root_mask_both_keys(self, test_domain):
        test_domain.config["telemetry"] = {"enabled": False}
        test_domain.config["logging"] = {}
        config = _dict_config([])
        config["filters"] = {
            "red_corr": {"()": lambda: ProteanRedactionFilter(["correlation_id"])},
            "red_caus": {"()": lambda: ProteanRedactionFilter(["causation_id"])},
        }
        config["root"]["filters"] = ["red_corr", "red_caus"]
        test_domain.configure_logging(dict_config=config)
        log_queue: queue.Queue[logging.LogRecord] = queue.Queue()

        _install_worker_log_queue(log_queue)  # type: ignore[arg-type]

        queue_handler = logging.getLogger().handlers[0]
        assert _count(queue_handler, ProteanRedactionFilter) == 2
        _assert_redaction_runs_last()
        record = self._queued_child_record(test_domain, log_queue)
        assert record.correlation_id == "[REDACTED]"  # type: ignore[attr-defined]
        assert record.causation_id == "[REDACTED]"  # type: ignore[attr-defined]

    def test_two_default_path_calls_mask_both_keys(self, test_domain):
        test_domain.config["telemetry"] = {"enabled": False}
        test_domain.config["logging"] = {"redact": ["correlation_id"]}
        test_domain.configure_logging(level="DEBUG", format="json")
        test_domain.config["logging"] = {"redact": ["causation_id"]}
        test_domain.configure_logging(level="DEBUG", format="json")
        log_queue: queue.Queue[logging.LogRecord] = queue.Queue()

        _install_worker_log_queue(log_queue)  # type: ignore[arg-type]

        _assert_redaction_runs_last()
        record = self._queued_child_record(test_domain, log_queue)
        assert record.causation_id == "[REDACTED]"  # type: ignore[attr-defined]
        assert record.correlation_id == "[REDACTED]"  # type: ignore[attr-defined]

    def test_same_keys_twice_leave_one_redaction_filter(self, telemetry_domain):
        telemetry_domain.config["logging"] = {"redact": ["correlation_id"]}
        telemetry_domain.configure_logging(level="DEBUG", format="json")
        telemetry_domain.configure_logging(level="DEBUG", format="json")
        log_queue: queue.Queue[logging.LogRecord] = queue.Queue()

        _install_worker_log_queue(log_queue)  # type: ignore[arg-type]

        queue_handler = logging.getLogger().handlers[0]
        assert _count(queue_handler, ProteanRedactionFilter) == 1
        assert isinstance(queue_handler.filters[-1], ProteanRedactionFilter)
        _assert_redaction_runs_last()

    def test_handler_filter_with_covered_keys_is_not_added(self, test_domain):
        test_domain.config["logging"] = {"redact": ["correlation_id", "causation_id"]}
        test_domain.configure_logging(level="DEBUG", format="json")
        root = logging.getLogger()
        root.handlers[0].addFilter(ProteanRedactionFilter(["causation_id"]))
        log_queue: queue.Queue[logging.LogRecord] = queue.Queue()

        _install_worker_log_queue(log_queue)  # type: ignore[arg-type]

        queue_handler = root.handlers[0]
        assert _count(queue_handler, ProteanRedactionFilter) == 1
        redaction = [
            f for f in queue_handler.filters if isinstance(f, ProteanRedactionFilter)
        ]
        assert redaction[0] in root.filters

    def test_redaction_filter_only_on_root_is_collected(self, test_domain):
        test_domain.config["telemetry"] = {"enabled": False}
        test_domain.config["logging"] = {"redact": ["correlation_id"]}
        test_domain.configure_logging(level="DEBUG", format="json")
        root = logging.getLogger()
        root_only = ProteanRedactionFilter(["causation_id"])
        root.addFilter(root_only)
        assert all(root_only not in h.filters for h in root.handlers)
        log_queue: queue.Queue[logging.LogRecord] = queue.Queue()

        _install_worker_log_queue(log_queue)  # type: ignore[arg-type]

        assert root_only in root.handlers[0].filters
        record = self._queued_child_record(test_domain, log_queue)
        assert record.correlation_id == "[REDACTED]"  # type: ignore[attr-defined]
        assert record.causation_id == "[REDACTED]"  # type: ignore[attr-defined]

    def test_redaction_placed_before_correlation_on_root_runs_last(self, test_domain):
        test_domain.config["telemetry"] = {"enabled": False}
        test_domain.config["logging"] = {"redact": ["correlation_id"]}
        test_domain.configure_logging(level="DEBUG", format="json")
        root = logging.getLogger()
        root.filters = sorted(
            root.filters, key=lambda f: not isinstance(f, ProteanRedactionFilter)
        )
        assert isinstance(root.filters[0], ProteanRedactionFilter)
        log_queue: queue.Queue[logging.LogRecord] = queue.Queue()

        _install_worker_log_queue(log_queue)  # type: ignore[arg-type]

        _assert_redaction_runs_last()
        record = self._queued_child_record(test_domain, log_queue)
        assert record.correlation_id == "[REDACTED]"  # type: ignore[attr-defined]


_PROTEAN_FILTERS = (
    ProteanCorrelationFilter,
    OTelTraceContextFilter,
    ProteanRedactionFilter,
)


def _assert_redaction_runs_last() -> None:
    root = logging.getLogger()
    assert root.handlers
    for target in [root, *root.handlers]:
        protean_filters = [f for f in target.filters if isinstance(f, _PROTEAN_FILTERS)]
        assert protean_filters
        assert isinstance(protean_filters[-1], ProteanRedactionFilter)


@pytest.mark.no_test_domain
class TestMoveRedactionFilterLast:
    def test_no_redaction_filter_leaves_filters_alone(self):
        root = logging.getLogger()
        correlation, otel = ProteanCorrelationFilter(), OTelTraceContextFilter()
        root.filters = [correlation, otel]
        handler = _Recorder([])
        handler.filters = [otel, correlation]
        root.handlers = [handler]

        _move_redaction_filter_last()

        assert root.filters == [correlation, otel]
        assert handler.filters == [otel, correlation]

    def test_moves_redaction_after_others_and_keeps_relative_order(self):
        root = logging.getLogger()
        first_redact = ProteanRedactionFilter(["a"])
        second_redact = ProteanRedactionFilter(["b"])
        correlation, otel = ProteanCorrelationFilter(), OTelTraceContextFilter()
        user = logging.Filter("user")
        root.filters = [first_redact, correlation, second_redact, user, otel]
        handler = _Recorder([])
        handler.filters = [second_redact, otel, first_redact, correlation]
        root.handlers = [handler]

        _move_redaction_filter_last()

        assert root.filters == [correlation, user, otel, first_redact, second_redact]
        assert handler.filters == [otel, correlation, second_redact, first_redact]

    def test_filter_after_last_context_filter_stays_after_redaction(self):
        root = logging.getLogger()
        redact, correlation = ProteanRedactionFilter(), ProteanCorrelationFilter()
        user = logging.Filter("user")
        root.filters = [redact, correlation, user]
        root.handlers = []

        _move_redaction_filter_last()

        assert root.filters == [correlation, redact, user]

    def test_redaction_already_after_context_filters_is_left_alone(self):
        root = logging.getLogger()
        redact, correlation = ProteanRedactionFilter(), ProteanCorrelationFilter()
        user = logging.Filter("user")
        original = [correlation, redact, user]
        root.filters = original
        root.handlers = []

        _move_redaction_filter_last()

        assert root.filters is original
        assert root.filters == [correlation, redact, user]

    def test_reorder_binds_a_new_list(self):
        root = logging.getLogger()
        redact, correlation = ProteanRedactionFilter(), ProteanCorrelationFilter()
        original = [redact, correlation]
        root.filters = original
        root.handlers = []

        _move_redaction_filter_last()

        assert root.filters == [correlation, redact]
        assert original == [redact, correlation]

    def test_without_handlers_only_root_is_reordered(self):
        root = logging.getLogger()
        redact, correlation = ProteanRedactionFilter(), ProteanCorrelationFilter()
        root.filters = [redact, correlation]
        root.handlers = []

        _move_redaction_filter_last()

        assert root.filters == [correlation, redact]


class TestRedactionRunsAfterContextFilters:
    """Ids written by the context filters are masked when listed in ``redact``."""

    def _format_with_ids(self, records: list[logging.LogRecord]) -> str:
        assert records
        return logging.Formatter(
            "corr=%(correlation_id)s caus=%(causation_id)s %(message)s"
        ).format(records[-1])

    def test_correlation_ids_masked_on_default_path(self, test_domain):
        test_domain.config["logging"] = {"redact": ["correlation_id", "causation_id"]}
        records: list[logging.LogRecord] = []
        with test_domain.domain_context():
            test_domain.configure_logging(level="DEBUG", format="json")
            _record_root_handler(records)
            g.correlation_id = "secret-corr-123"
            g.causation_id = "secret-caus-456"
            logging.getLogger(CHILD_LOGGER).warning("order placed")

        output = self._format_with_ids(records)
        assert output == "corr=[REDACTED] caus=[REDACTED] order placed"
        assert "secret-corr-123" not in output
        assert "secret-caus-456" not in output

    def test_ids_masked_on_dict_config_path_with_telemetry(self, telemetry_domain):
        telemetry_domain.config["logging"] = {
            "redact": ["correlation_id", "causation_id", "trace_id", "span_id"]
        }
        records: list[logging.LogRecord] = []
        with telemetry_domain.domain_context():
            telemetry_domain.configure_logging(dict_config=_dict_config(records))
            g.correlation_id = "secret-corr-123"
            g.causation_id = "secret-caus-456"
            tracer = SDKTracerProvider().get_tracer("test")
            with tracer.start_as_current_span("redacted-span"):
                logging.getLogger(CHILD_LOGGER).warning("order placed")

        assert self._format_with_ids(records) == (
            "corr=[REDACTED] caus=[REDACTED] order placed"
        )
        assert records[-1].trace_id == "[REDACTED]"  # type: ignore[attr-defined]
        assert records[-1].span_id == "[REDACTED]"  # type: ignore[attr-defined]

    def test_correlation_ids_masked_on_root_logger_records(self, test_domain):
        test_domain.config["logging"] = {"redact": ["correlation_id"]}
        records: list[logging.LogRecord] = []
        with test_domain.domain_context():
            test_domain.configure_logging(level="DEBUG", format="json")
            _record_root_handler(records)
            g.correlation_id = "secret-corr-123"
            logging.getLogger().warning("on root")

        assert records
        assert records[-1].correlation_id == "[REDACTED]"  # type: ignore[attr-defined]

    def test_trace_ids_masked_with_telemetry(self, telemetry_domain):
        telemetry_domain.config["logging"] = {"redact": ["trace_id", "span_id"]}
        telemetry_domain.configure_logging(level="DEBUG", format="json")
        records: list[logging.LogRecord] = []
        _record_root_handler(records)
        tracer = SDKTracerProvider().get_tracer("test")
        with tracer.start_as_current_span("redacted-span") as span:
            _log_on_child()
        context = span.get_span_context()

        assert records
        assert records[-1].trace_id == "[REDACTED]"  # type: ignore[attr-defined]
        assert records[-1].span_id == "[REDACTED]"  # type: ignore[attr-defined]
        assert f"{context.trace_id:032x}" not in vars(records[-1]).values()

    def test_ids_kept_when_not_listed_in_redact(self, telemetry_domain):
        telemetry_domain.config["logging"] = {"redact": ["password"]}
        records: list[logging.LogRecord] = []
        with telemetry_domain.domain_context():
            telemetry_domain.configure_logging(level="DEBUG", format="json")
            _record_root_handler(records)
            g.correlation_id = "corr-123"
            tracer = SDKTracerProvider().get_tracer("test")
            with tracer.start_as_current_span("plain-span") as span:
                _log_on_child(password="s3cret")
        context = span.get_span_context()

        assert records
        assert records[-1].correlation_id == "corr-123"  # type: ignore[attr-defined]
        assert records[-1].trace_id == f"{context.trace_id:032x}"  # type: ignore[attr-defined]
        assert records[-1].password == "[REDACTED]"  # type: ignore[attr-defined]

    @pytest.mark.parametrize("telemetry", [False, True])
    def test_order_on_default_path_after_one_and_two_calls(
        self, test_domain, telemetry
    ):
        test_domain.config["telemetry"] = {"enabled": telemetry}
        test_domain.config["logging"] = {"redact": ["correlation_id"]}

        test_domain.configure_logging(level="DEBUG", format="json")
        _assert_redaction_runs_last()

        test_domain.configure_logging(level="DEBUG", format="json")
        _assert_redaction_runs_last()

    def test_order_on_dict_config_path_after_one_and_two_calls(self, test_domain):
        test_domain.config["telemetry"] = {"enabled": True}
        records: list[logging.LogRecord] = []
        config = _dict_config(records)

        test_domain.configure_logging(dict_config=config, redact=["correlation_id"])
        _assert_redaction_runs_last()

        test_domain.configure_logging(dict_config=config, redact=["correlation_id"])
        _assert_redaction_runs_last()

        with test_domain.domain_context():
            g.correlation_id = "secret-corr-123"
            _log_on_child()
        assert records
        assert records[-1].correlation_id == "[REDACTED]"  # type: ignore[attr-defined]

    @pytest.mark.no_test_domain
    def test_dict_config_call_reorders_redaction_already_on_root(self):
        records: list[logging.LogRecord] = []
        config = _dict_config(records)
        root = logging.getLogger()
        # User code (or an older Protean) can leave redaction before the
        # correlation filter on the root logger.
        earlier_redact = ProteanRedactionFilter(["correlation_id"])
        root.filters = [earlier_redact, ProteanCorrelationFilter()]
        with patch.dict("os.environ", {}, clear=True):
            configure_logging(dict_config=config, redact=["correlation_id"])

        _assert_redaction_runs_last()
        assert root.filters[-1] is earlier_redact

    @pytest.mark.no_test_domain
    def test_default_path_call_reorders_redaction_already_on_root(self):
        root = logging.getLogger()
        earlier_redact = ProteanRedactionFilter(["correlation_id"])
        root.filters = [earlier_redact, ProteanCorrelationFilter()]
        with patch.dict("os.environ", {}, clear=True):
            configure_logging(level="DEBUG", format="json", redact=["correlation_id"])

        assert isinstance(root.filters[-1], ProteanRedactionFilter)
        assert isinstance(root.filters[0], ProteanCorrelationFilter)

    def test_user_filter_added_between_calls_keeps_its_place(self, test_domain):
        test_domain.config["logging"] = {"redact": ["password"]}
        test_domain.configure_logging(level="DEBUG", format="json")
        root = logging.getLogger()
        audit = logging.Filter("audit")
        root.addFilter(audit)

        test_domain.configure_logging(level="DEBUG", format="json")

        assert root.filters[-1] is audit
        assert isinstance(root.filters[-2], ProteanRedactionFilter)

    def test_redaction_declared_on_root_in_dict_config_covers_handlers(
        self, test_domain
    ):
        records: list[logging.LogRecord] = []
        config = _dict_config(records)
        config["filters"] = {
            "red": {"()": lambda: ProteanRedactionFilter(["correlation_id"])}
        }
        config["root"]["filters"] = ["red"]
        test_domain.config["logging"] = {}

        test_domain.configure_logging(dict_config=config)

        handler = logging.getLogger().handlers[0]
        assert _count(handler, ProteanRedactionFilter) == 1
        _assert_redaction_runs_last()
        with test_domain.domain_context():
            g.correlation_id = "secret-corr-123"
            _log_on_child()
        assert records
        assert records[-1].correlation_id == "[REDACTED]"  # type: ignore[attr-defined]

    def test_dict_config_reconfigure_with_new_key_masks_both_keys(self, test_domain):
        test_domain.config["telemetry"] = {"enabled": False}
        test_domain.config["logging"] = {}
        records: list[logging.LogRecord] = []
        config = _dict_config(records)

        test_domain.configure_logging(dict_config=config, redact=["correlation_id"])
        test_domain.configure_logging(dict_config=config, redact=["causation_id"])

        handler = logging.getLogger().handlers[0]
        assert _count(handler, ProteanRedactionFilter) == 2
        _assert_redaction_runs_last()
        with test_domain.domain_context():
            g.correlation_id = "secret-corr-123"
            g.causation_id = "secret-caus-456"
            _log_on_child()
        assert records
        assert records[-1].correlation_id == "[REDACTED]"  # type: ignore[attr-defined]
        assert records[-1].causation_id == "[REDACTED]"  # type: ignore[attr-defined]

    def test_worker_queue_handler_keeps_redaction_last(self, test_domain):
        test_domain.config["logging"] = {"redact": ["correlation_id"]}
        test_domain.configure_logging(level="DEBUG", format="json")
        log_queue: queue.Queue[logging.LogRecord] = queue.Queue()

        _install_worker_log_queue(log_queue)  # type: ignore[arg-type]

        _assert_redaction_runs_last()


def _protean_json_formatter() -> logging.Formatter:
    return _build_processor_formatter("production", "json", [])


def _structlog_json_formatter() -> logging.Formatter:
    return structlog.stdlib.ProcessorFormatter(
        processor=structlog.processors.JSONRenderer()
    )


def _plain_formatter() -> logging.Formatter:
    return logging.Formatter("%(message)s")


class _PrefixingQueueHandler(logging.handlers.QueueHandler):
    def prepare(self, record: logging.LogRecord) -> logging.LogRecord:
        prepared = super().prepare(record)
        prepared.msg = f"own: {prepared.msg}"
        return prepared


class _MaskingFormatQueueHandler(logging.handlers.QueueHandler):
    def format(self, record: logging.LogRecord) -> str:
        return super().format(record).replace("SSN", "***")


class _EnqueueOnlyQueueHandler(logging.handlers.QueueHandler):
    def enqueue(self, record: logging.LogRecord) -> None:
        super().enqueue(record)


class TestRedactionBehindAQueueHandler:
    """A redaction filter behind a declared QueueHandler masks get_logger() events."""

    IDS = ("password", "ssn", "correlation_id")

    def _config(
        self,
        out: io.StringIO,
        formatter: Callable[[], logging.Formatter] = _protean_json_formatter,
        **queue_handler: Any,
    ) -> dict[str, Any]:
        return {
            "version": 1,
            "disable_existing_loggers": False,
            "formatters": {"target": {"()": formatter}},
            "filters": {
                "red": {"()": lambda: ProteanRedactionFilter(["correlation_id", "ssn"])}
            },
            "handlers": {
                "target": {
                    "class": "logging.StreamHandler",
                    "stream": out,
                    "formatter": "target",
                    "filters": ["red"],
                },
                "queue": {
                    "class": "logging.handlers.QueueHandler",
                    "handlers": ["target"],
                    **queue_handler,
                },
            },
            "root": {"handlers": ["queue"], "level": "DEBUG"},
        }

    def _queue_handler(self) -> logging.handlers.QueueHandler:
        handler = logging.getHandlerByName("queue")
        assert isinstance(handler, logging.handlers.QueueHandler)
        return handler

    @contextmanager
    def _listening(
        self, listener: logging.handlers.QueueListener | None = None
    ) -> Iterator[None]:
        """Run *listener*, or the declared one, and drain it on exit."""
        listener = listener or self._queue_handler().listener
        assert listener is not None
        listener.start()
        try:
            yield
        finally:
            listener.stop()

    def _log_event(self, domain: Domain, **extra: Any) -> None:
        with domain.domain_context():
            g.correlation_id = "CORR"
            get_logger("app").info(
                "order.placed", password="PW", ssn="SSN", order_id="o-1", **extra
            )

    def _event_record(self, **extra: Any) -> logging.LogRecord:
        """Return the record that a get_logger() call hands to the root handlers."""
        records: list[logging.LogRecord] = []
        root = logging.getLogger()
        recorder = _Recorder(records)
        root.addHandler(recorder)
        try:
            get_logger("app").info("order.placed", ssn="SSN", **extra)
        finally:
            root.removeHandler(recorder)
        [record] = records
        return record

    def _queued(self, value: Any) -> Any:
        """Return *value* as the declared QueueHandler queues it in an event field."""
        configure_logging(dict_config=self._config(io.StringIO()))
        record = self._event_record(value=value)
        return self._queue_handler().prepare(record).msg["value"]

    @pytest.mark.parametrize(
        "formatter", [_protean_json_formatter, _structlog_json_formatter]
    )
    def test_json_target_writes_one_flat_masked_line(self, test_domain, formatter):
        out = io.StringIO()
        configure_logging(dict_config=self._config(out, formatter))

        with self._listening():
            self._log_event(test_domain)

        [line] = out.getvalue().splitlines()
        rendered = json.loads(line)
        assert rendered["event"] == "order.placed"
        assert rendered["order_id"] == "o-1"
        assert {key: rendered[key] for key in self.IDS} == dict.fromkeys(
            self.IDS, "[REDACTED]"
        )

    def test_plain_target_writes_one_masked_line(self, test_domain):
        out = io.StringIO()
        configure_logging(dict_config=self._config(out, _plain_formatter))

        with self._listening():
            self._log_event(test_domain)

        [line] = out.getvalue().splitlines()
        for key in self.IDS:
            assert f"'{key}': '[REDACTED]'" in line
        assert "'order_id': 'o-1'" in line

    def test_unfiltered_target_listed_first_writes_the_original_values(
        self, test_domain
    ):
        open_out, masked_out = io.StringIO(), io.StringIO()
        config = self._config(masked_out, handlers=["open", "target"])
        config["handlers"]["open"] = {
            "class": "logging.StreamHandler",
            "stream": open_out,
            "formatter": "target",
        }
        configure_logging(dict_config=config)

        with self._listening():
            self._log_event(test_domain)

        [open_line] = open_out.getvalue().splitlines()
        [masked_line] = masked_out.getvalue().splitlines()
        original, masked = json.loads(open_line), json.loads(masked_line)
        assert [original[key] for key in self.IDS] == ["PW", "SSN", "CORR"]
        assert [masked[key] for key in self.IDS] == ["[REDACTED]"] * 3

    def test_filter_on_a_listener_built_in_code_masks(self, test_domain):
        configure_logging(dict_config=self._config(io.StringIO()))
        out = io.StringIO()
        target = logging.StreamHandler(out)
        target.setFormatter(_protean_json_formatter())
        target.addFilter(ProteanRedactionFilter(["ssn"]))

        with self._listening(
            logging.handlers.QueueListener(self._queue_handler().queue, target)
        ):
            self._log_event(test_domain)

        [line] = out.getvalue().splitlines()
        rendered = json.loads(line)
        assert rendered["password"] == "[REDACTED]"
        assert rendered["ssn"] == "[REDACTED]"
        assert rendered["correlation_id"] == "CORR"

    def test_queue_handler_on_a_named_logger_masks(self, test_domain):
        out = io.StringIO()
        config = self._config(out)
        config["root"]["handlers"] = []
        config["loggers"] = {
            "app": {"handlers": ["queue"], "level": "DEBUG", "propagate": False}
        }
        configure_logging(dict_config=config)

        with self._listening():
            self._log_event(test_domain)

        [line] = out.getvalue().splitlines()
        rendered = json.loads(line)
        assert [rendered[key] for key in self.IDS] == ["[REDACTED]"] * 3
        assert rendered["order_id"] == "o-1"

    def test_unpicklable_value_crosses_a_process_queue_as_its_repr(self, test_domain):
        out = io.StringIO()
        process_queue: Any = multiprocessing.Queue()
        lock = threading.Lock()
        try:
            configure_logging(
                dict_config=self._config(out, queue={"()": lambda: process_queue})
            )
            with self._listening():
                self._log_event(test_domain, lock=lock)
        finally:
            process_queue.close()
            process_queue.join_thread()

        [line] = out.getvalue().splitlines()
        rendered = json.loads(line)
        assert rendered["event"] == "order.placed"
        assert rendered["lock"] == repr(lock)
        assert rendered["ssn"] == "[REDACTED]"

    def test_second_configure_call_masks_and_writes_one_line(self, test_domain):
        out = io.StringIO()
        config = self._config(out)
        configure_logging(dict_config=config)
        configure_logging(dict_config=config)

        with self._listening():
            self._log_event(test_domain)

        [line] = out.getvalue().splitlines()
        assert json.loads(line)["ssn"] == "[REDACTED]"

    def test_root_handler_beside_the_queue_handler_gets_the_event_dict(
        self, test_domain
    ):
        out, beside_out = io.StringIO(), io.StringIO()
        config = self._config(out)
        config["handlers"]["beside"] = {
            "class": "logging.StreamHandler",
            "stream": beside_out,
            "formatter": "target",
        }
        config["root"]["handlers"] = ["queue", "beside"]
        configure_logging(dict_config=config)

        with self._listening():
            self._log_event(test_domain)

        [line] = out.getvalue().splitlines()
        [beside_line] = beside_out.getvalue().splitlines()
        assert json.loads(line)["ssn"] == "[REDACTED]"
        assert json.loads(beside_line)["event"] == "order.placed"
        assert json.loads(beside_line)["ssn"] == "SSN"

    def test_prepare_leaves_the_original_record_unchanged(self):
        configure_logging(dict_config=self._config(io.StringIO()))
        record = self._event_record()
        before = dict(vars(record))

        prepared = self._queue_handler().prepare(record)
        prepared.msg["ssn"] = "changed"

        assert vars(record) == before
        assert record.msg["ssn"] == "SSN"

    def test_subclass_with_its_own_prepare_is_left_alone(self):
        config = self._config(io.StringIO())
        config["handlers"]["queue"]["class"] = f"{__name__}._PrefixingQueueHandler"
        configure_logging(dict_config=config)
        record = self._event_record()

        prepared = self._queue_handler().prepare(record)

        expected = _PrefixingQueueHandler(queue.Queue()).prepare(record)
        assert prepared.msg.startswith("own: {")
        assert vars(prepared) == vars(expected)

    @pytest.mark.parametrize("declared", [True, False])
    def test_queue_handler_with_its_own_formatter_sends_its_text(self, declared):
        config = self._config(io.StringIO())
        config["formatters"]["own"] = {"format": "own %(message)s"}
        if declared:
            config["handlers"]["queue"]["formatter"] = "own"
        configure_logging(dict_config=config)
        handler = self._queue_handler()
        if not declared:
            handler.setFormatter(logging.Formatter("own %(message)s"))
        record = self._event_record()

        prepared = handler.prepare(record)

        stock = logging.handlers.QueueHandler(queue.Queue())
        stock.setFormatter(logging.Formatter("own %(message)s"))
        assert prepared.msg.startswith("own {")
        assert vars(prepared) == vars(stock.prepare(record))

    @pytest.mark.parametrize("with_exception", [False, True])
    def test_stdlib_record_is_prepared_as_the_stock_handler_does(self, with_exception):
        configure_logging(dict_config=self._config(io.StringIO()))
        exc_info = None
        if with_exception:
            try:
                raise ValueError("boom")
            except ValueError:
                exc_info = sys.exc_info()
        record = logging.LogRecord(
            "app", logging.INFO, __file__, 1, "order %s", ("o-1",), exc_info
        )

        prepared = self._queue_handler().prepare(record)

        expected = logging.handlers.QueueHandler(queue.Queue()).prepare(record)
        assert prepared.msg.startswith("order o-1")
        assert ("boom" in prepared.msg) is with_exception
        assert vars(prepared) == vars(expected)

    def test_dict_config_without_handlers_is_accepted(self):
        configure_logging(dict_config={"version": 1, "disable_existing_loggers": False})

        assert _count(logging.getLogger(), ProteanCorrelationFilter) == 1

    def test_subclass_with_its_own_format_queues_its_text(self):
        config = self._config(io.StringIO())
        config["handlers"]["queue"]["class"] = f"{__name__}._MaskingFormatQueueHandler"
        configure_logging(dict_config=config)

        prepared = self._queue_handler().prepare(self._event_record())

        assert "'ssn': '***'" in prepared.msg

    def test_subclass_that_overrides_only_enqueue_masks(self, test_domain):
        out = io.StringIO()
        config = self._config(out)
        config["handlers"]["queue"]["class"] = f"{__name__}._EnqueueOnlyQueueHandler"
        configure_logging(dict_config=config)

        with self._listening():
            self._log_event(test_domain)

        assert json.loads(out.getvalue())["ssn"] == "[REDACTED]"

    def test_every_declared_queue_handler_keeps_the_event_dict(self):
        config = self._config(io.StringIO())
        config["handlers"]["second"] = dict(config["handlers"]["queue"])
        # logging keeps only a weak reference to a handler that no logger uses
        config["root"]["handlers"].append("second")
        configure_logging(dict_config=config)
        record = self._event_record()

        for name in ("queue", "second"):
            handler = logging.getHandlerByName(name)
            assert isinstance(handler, logging.handlers.QueueHandler)
            assert handler.prepare(record).msg["ssn"] == "SSN"

    def test_handlers_section_given_as_a_cfg_reference_masks(self, test_domain):
        out = io.StringIO()
        config = self._config(out)
        config["shared"] = config["handlers"]
        config["handlers"] = "cfg://shared"
        configure_logging(dict_config=config)

        with self._listening():
            self._log_event(test_domain)

        assert json.loads(out.getvalue())["ssn"] == "[REDACTED]"

    def test_incremental_call_keeps_masking(self, test_domain):
        out = io.StringIO()
        configure_logging(dict_config=self._config(out))
        configure_logging(
            dict_config={
                "version": 1,
                "incremental": True,
                "handlers": {"queue": {"level": "INFO"}},
            }
        )

        with self._listening():
            self._log_event(test_domain)

        [line] = out.getvalue().splitlines()
        assert json.loads(line)["ssn"] == "[REDACTED]"

    def test_incremental_call_leaves_a_handler_named_in_code_alone(self):
        configure_logging(dict_config=self._config(io.StringIO()))
        in_code = logging.handlers.QueueHandler(queue.Queue())
        in_code.name = "in_code"
        declared = logging.getHandlerByName("queue")

        configure_logging(
            dict_config={
                "version": 1,
                "incremental": True,
                "handlers": {"queue": {"level": "INFO"}},
            }
        )

        event = {"event": "order.placed", "ssn": "SSN"}
        record = logging.LogRecord("app", logging.INFO, "", 0, event, None, None)
        record._logger = record._name = "app"
        assert in_code.prepare(record).msg == str(event)
        assert declared.prepare(record).msg == event

    def test_filter_declared_on_the_root_logger_masks(self, test_domain):
        out = io.StringIO()
        config = self._config(out)
        config["handlers"]["target"]["filters"] = []
        config["root"]["filters"] = ["red"]
        configure_logging(dict_config=config)

        with self._listening():
            self._log_event(test_domain)

        rendered = json.loads(out.getvalue())
        assert [rendered[key] for key in self.IDS] == ["[REDACTED]"] * 3

    def test_traceback_is_written_once_after_a_plain_formatter_ran(self):
        out = io.StringIO()
        config = self._config(out, _plain_formatter)
        config["handlers"]["beside"] = {
            "class": "logging.StreamHandler",
            "stream": io.StringIO(),
            "formatter": "target",
        }
        config["root"]["handlers"] = ["beside", "queue"]
        configure_logging(dict_config=config)

        with self._listening():
            try:
                raise ValueError("boom")
            except ValueError:
                get_logger("app").exception("order.failed")

        assert out.getvalue().count("ValueError: boom") == 1

    def test_stdlib_record_with_a_logger_extra_keeps_its_arguments(self):
        configure_logging(dict_config=self._config(io.StringIO()))
        record = logging.LogRecord(
            "app", logging.INFO, __file__, 1, {"a": "%s"}, ("ARG",), None
        )
        record._logger = "x"

        prepared = self._queue_handler().prepare(record)

        assert prepared.msg == "{'a': 'ARG'}"

    def test_stdlib_record_shaped_like_an_event_keeps_its_arguments(self):
        configure_logging(dict_config=self._config(io.StringIO()))
        record = logging.LogRecord(
            "app", logging.INFO, __file__, 1, {"event": "order %s"}, ("ARG",), None
        )
        record._logger = record._name = "x"

        prepared = self._queue_handler().prepare(record)

        expected = logging.handlers.QueueHandler(queue.Queue()).prepare(record)
        assert prepared.msg == "{'event': 'order ARG'}"
        assert vars(prepared) == vars(expected)

    def test_text_cached_by_an_earlier_formatter_is_not_queued(self):
        configure_logging(dict_config=self._config(io.StringIO()))
        record = self._event_record(password="PW")
        logging.Formatter("%(message)s").format(record)
        assert "PW" in record.message

        prepared = self._queue_handler().prepare(record)
        ProteanRedactionFilter(["ssn"]).filter(prepared)

        assert "PW" not in repr(vars(prepared))
        assert "SSN" not in repr(vars(prepared))
        assert "PW" in record.message

    def test_parent_and_children_that_link_back_are_each_written_once(self):
        parent: dict[str, Any] = {"name": "p"}
        parent["children"] = [{"id": i, "parent": parent} for i in range(40)]

        assert self._queued(parent) == {
            "name": "p",
            "children": [{"id": i, "parent": "{...}"} for i in range(40)],
        }

    def test_dicts_that_all_link_to_each_other_are_each_written_once(self):
        nodes: list[dict[str, Any]] = [{"name": f"n{i}"} for i in range(4)]
        for node in nodes:
            node["links"] = [other for other in nodes if other is not node]

        queued = repr(self._queued(nodes[0]))

        assert [queued.count(f"'n{i}'") for i in range(4)] == [1, 1, 1, 1]

    def test_cycle_that_reaches_the_depth_limit_ends_in_a_marker(self):
        nodes: list[dict[str, Any]] = [{} for _ in range(12)]
        for node, following in zip(nodes, [*nodes[1:], nodes[0]], strict=True):
            node["next"] = following

        queued = self._queued(nodes[0])

        depth = 1
        while isinstance(queued, dict):
            queued = queued["next"]
            depth += 1
        assert (depth, queued) == (10, "{...}")

    def test_list_and_tuple_cycles_end_in_their_own_marker(self):
        items: list[Any] = [1]
        items.append(items)
        holder: dict[str, Any] = {}
        pair = (holder, 2)
        holder["pair"] = pair

        assert self._queued(items) == [1, "[...]"]
        assert self._queued(pair) == ({"pair": "(...)"}, 2)

    def test_repeated_empty_container_in_a_cycle_stays_empty(self):
        empty: list[Any] = []
        value: dict[str, Any] = {"first": empty, "second": empty}
        value["self"] = value

        assert self._queued(value) == {"first": [], "second": [], "self": "{...}"}

    def test_value_shared_without_a_cycle_is_written_in_full(self):
        address = {"city": "Pune"}

        queued = self._queued({"billing": address, "shipping": address})

        assert queued == {"billing": {"city": "Pune"}, "shipping": {"city": "Pune"}}

    def test_builtin_values_keep_their_type(self):
        value = {"flag": True, "pair": (1, 2.5), "raw": b"x", "none": None}

        queued = self._queued(value)

        assert queued == value
        assert queued["flag"] is True
        assert type(queued["pair"]) is tuple

    def test_container_ten_levels_below_the_event_becomes_its_repr(self):
        value: Any = "leaf"
        for _ in range(10):
            value = [value]

        queued = self._queued(value)

        for _ in range(9):
            assert isinstance(queued, list)
            [queued] = queued
        assert queued == "['leaf']"

    def test_key_that_json_cannot_hold_becomes_its_repr(self):
        value = {("a", 1): 1, b"b": 2, "s": 3, 4: 4, 1.5: 5, None: 6, True: 7}

        assert self._queued(value) == {
            "('a', 1)": 1,
            "b'b'": 2,
            "s": 3,
            4: 4,
            1.5: 5,
            None: 6,
            True: 7,
        }

    def test_dict_that_grows_during_the_copy_is_queued(self):
        class Grows:
            def __repr__(self) -> str:
                value[f"added-{len(value)}"] = 1
                return "Grows()"

        value: dict[str, Any] = {"first": Grows(), "last": 2}

        queued = self._queued(value)

        assert queued["first"] == "Grows()"
        assert queued["last"] == 2
