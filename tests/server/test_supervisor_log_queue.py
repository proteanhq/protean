import enum
import json
import logging
import logging.handlers
import multiprocessing
import pickle
import queue
import shutil
import signal
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import structlog

from protean.domain import Domain
from protean.server.supervisor import (
    Supervisor,
    _build_queue_listener,
    _install_worker_log_queue,
    _WorkerQueueHandler,
)
from protean.utils.globals import g
from protean.utils.logging import (
    _build_shared_processors,
    configure_logging,
    get_logger,
)

WORKER_ONLY_PAYLOAD = Path(__file__).parent / "worker_only_payload.py"


class TwoArgError(Exception):
    """An exception that pickles and then fails to unpickle."""

    def __init__(self, a, b):
        super().__init__(f"{a}/{b}")


@pytest.fixture(autouse=True)
def _restore_signal_handlers():
    """Put back the handlers that ``Supervisor.run()`` installs."""
    signals = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
    saved = {sig: signal.getsignal(sig) for sig in signals}
    yield
    for sig, handler in saved.items():
        signal.signal(sig, handler)


def _exited_worker(**kwargs) -> MagicMock:
    worker = MagicMock()
    worker.is_alive.return_value = False
    worker.pid = 1
    worker.name = kwargs["name"]
    worker.exitcode = 0
    return worker


def _run(supervisor: Supervisor, ctx: MagicMock) -> None:
    with (
        patch("multiprocessing.get_context", return_value=ctx),
        patch("time.sleep"),
    ):
        supervisor.run()


class TestBuildQueueListener:
    def test_uses_root_logger_handlers(self):
        root = logging.getLogger()
        saved = list(root.handlers)
        try:
            h1 = logging.StreamHandler()
            h2 = logging.StreamHandler()
            root.handlers = [h1, h2]

            q: multiprocessing.Queue = multiprocessing.Queue(-1)
            listener = _build_queue_listener(q)

            assert isinstance(listener, logging.handlers.QueueListener)
            assert listener.handlers == (h1, h2)
        finally:
            root.handlers = saved

    def test_falls_back_to_stdout_when_no_handlers(self):
        root = logging.getLogger()
        saved = list(root.handlers)
        try:
            root.handlers = []

            q: multiprocessing.Queue = multiprocessing.Queue(-1)
            listener = _build_queue_listener(q)

            assert len(listener.handlers) == 1
            assert isinstance(listener.handlers[0], logging.StreamHandler)
            assert isinstance(
                listener.handlers[0].formatter, structlog.stdlib.ProcessorFormatter
            )
        finally:
            root.handlers = saved


class TestInstallWorkerLogQueue:
    def test_installs_single_queue_handler_and_closes_previous_handlers(self, tmp_path):
        root = logging.getLogger()
        saved = list(root.handlers)
        # A worker's state after configure_logging: a stream handler plus a
        # file handler on root.
        file_handler = logging.FileHandler(tmp_path / "worker.log")
        # A filter that is not one of Protean's stays on the root logger.
        other_filter = logging.Filter("app")
        root.addFilter(other_filter)
        try:
            root.handlers = [logging.StreamHandler(), file_handler]

            q: multiprocessing.Queue = multiprocessing.Queue(-1)
            _install_worker_log_queue(q)

            assert len(root.handlers) == 1
            assert isinstance(root.handlers[0], logging.handlers.QueueHandler)
            assert root.handlers[0].queue is q
            # A closed FileHandler has released its stream.
            assert file_handler.stream is None
            assert other_filter in root.filters
            assert other_filter not in root.handlers[0].filters
        finally:
            root.removeFilter(other_filter)
            root.handlers = saved


class TestWorkerQueueRendersGetLoggerEventsOnce:
    """A worker record crosses the queue and the supervisor's formatter renders it."""

    @pytest.fixture(autouse=True)
    def _bare_env(self, monkeypatch):
        for name in ("PROTEAN_ENV", "ENV", "ENVIRONMENT", "PROTEAN_LOG_LEVEL"):
            monkeypatch.delenv(name, raising=False)
        structlog.reset_defaults()

    def _send(self, log, configure=None) -> dict:
        if configure is None:
            configure_logging(level="INFO", format="json")
        else:
            configure()
        supervisor_formatter = logging.getLogger().handlers[0].formatter
        q: queue.Queue = queue.Queue(-1)
        _install_worker_log_queue(q)

        log()

        record = q.get_nowait()
        assert q.empty()
        # A multiprocessing queue pickles the record on its way to the supervisor.
        record = pickle.loads(pickle.dumps(record))
        return json.loads(supervisor_formatter.format(record))

    def test_get_logger_event_renders_flat_with_unpicklable_value(self):
        def callback():
            return None

        rendered = self._send(
            lambda: get_logger("app.worker").info(
                "order.placed", order_id="o-1", callback=callback
            )
        )

        assert rendered["event"] == "order.placed"
        assert rendered["order_id"] == "o-1"
        assert rendered["callback"] == repr(callback)
        assert rendered["logger"] == "app.worker"
        assert rendered["func_name"] == "<lambda>"

    def test_get_logger_event_leaves_the_worker_record_unchanged(self):
        configure_logging(level="INFO", format="json")
        q: queue.Queue = queue.Queue(-1)
        _install_worker_log_queue(q)
        seen: list[logging.LogRecord] = []
        logging.getLogger().handlers[0].addFilter(lambda r: seen.append(r) or True)

        def callback():
            return None

        get_logger("app.worker").info("order.placed", callback=callback)

        [original] = seen
        queued = q.get_nowait()
        assert original.msg["callback"] is callback
        assert queued.msg["callback"] == repr(callback)

    def test_stdlib_record_renders_flat(self):
        rendered = self._send(
            lambda: logging.getLogger("app.worker").info(
                "order.placed", extra={"order_id": "o-1"}
            )
        )

        assert rendered["event"] == "order.placed"
        assert rendered["order_id"] == "o-1"
        assert rendered["logger"] == "app.worker"

    def test_get_logger_exception_crosses_the_queue(self):
        def log():
            try:
                raise ValueError("boom")
            except ValueError:
                get_logger("app.worker").exception("order.failed")

        rendered = self._send(log)

        assert rendered["event"] == "order.failed"
        assert rendered["exception"].count("Traceback (most recent call last)") == 1
        assert "ValueError: boom" in rendered["exception"]

    def test_dict_keeps_its_structure_around_an_unpicklable_leaf(self):
        def callback():
            return None

        rendered = self._send(
            lambda: get_logger("app.worker").info(
                "order.placed",
                details={"ok": 1, "bad": callback, "items": [2, callback]},
            )
        )

        assert rendered["details"] == {
            "ok": 1,
            "bad": repr(callback),
            "items": [2, repr(callback)],
        }

    def test_queued_event_is_detached_from_a_mutable_value(self):
        payload = bytearray(b"before")
        configure_logging(level="INFO", format="json")
        q: queue.Queue = queue.Queue(-1)
        _install_worker_log_queue(q)

        get_logger("app.worker").info("order.placed", payload=payload)
        payload[:] = b"after"

        assert q.get_nowait().msg["payload"] == repr(bytearray(b"before"))

    def test_str_enum_value_becomes_a_plain_str(self):
        class Status(enum.StrEnum):
            PLACED = "placed"

        configure_logging(level="INFO", format="json")
        q: queue.Queue = queue.Queue(-1)
        _install_worker_log_queue(q)

        get_logger("app.worker").info("order.placed", status=Status.PLACED)

        queued = q.get_nowait().msg["status"]
        assert type(queued) is str
        assert queued == "placed"

    def test_none_value_stays_none(self):
        configure_logging(level="INFO", format="json")
        q: queue.Queue = queue.Queue(-1)
        _install_worker_log_queue(q)

        get_logger("app.worker").info("order.placed", coupon=None, tags=[None])

        queued = q.get_nowait().msg
        assert queued["coupon"] is None
        assert queued["tags"] == [None]

    def test_value_from_a_worker_only_import_root_crosses_to_another_process(
        self, tmp_path, monkeypatch
    ):
        shutil.copyfile(WORKER_ONLY_PAYLOAD, tmp_path / "worker_only_payload.py")
        monkeypatch.syspath_prepend(str(tmp_path))
        from worker_only_payload import Payload

        configure_logging(level="INFO", format="json")
        q: queue.Queue = queue.Queue(-1)
        _install_worker_log_queue(q)

        get_logger("app.worker").info("order.placed", payload=Payload())

        # The receiver runs without tmp_path on sys.path, as a supervisor that
        # did not run domain discovery.
        receiver = "import pickle, sys; print(pickle.loads(sys.stdin.buffer.read()).msg['payload'])"
        received = subprocess.run(
            [sys.executable, "-c", receiver],
            input=pickle.dumps(q.get_nowait()),
            capture_output=True,
            check=True,
            cwd=tmp_path.parent,
        )
        assert received.stdout.decode().strip() == "Payload()"

    def test_unpicklable_key_becomes_its_repr(self):
        key = TwoArgError(1, 2)
        configure_logging(level="INFO", format="json")
        q: queue.Queue = queue.Queue(-1)
        _install_worker_log_queue(q)

        get_logger("app.worker").info("order.placed", details={key: "v"})

        queued = q.get_nowait()
        assert queued.msg["details"] == {repr(key): "v"}

    def test_value_whose_repr_raises_is_named_by_type(self):
        class Opaque:
            def __reduce__(self):
                raise TypeError("no pickling")

            def __repr__(self):
                raise RuntimeError("no repr")

        rendered = self._send(
            lambda: get_logger("app.worker").info("order.placed", thing=Opaque())
        )

        assert rendered["thing"] == (
            "<unrepresentable TestWorkerQueueRendersGetLoggerEventsOnce."
            "test_value_whose_repr_raises_is_named_by_type.<locals>.Opaque>"
        )

    def test_value_that_fails_to_unpickle_crosses_a_multiprocessing_queue(self):
        configure_logging(level="INFO", format="json")
        supervisor_formatter = logging.getLogger().handlers[0].formatter
        q: multiprocessing.Queue = multiprocessing.Queue(-1)
        _install_worker_log_queue(q)
        error = TwoArgError(1, 2)

        get_logger("app.worker").error("order.failed", error=error)

        record = q.get(timeout=5)
        rendered = json.loads(supervisor_formatter.format(record))
        assert rendered["event"] == "order.failed"
        assert rendered["error"] == repr(error)

    def test_dict_config_get_logger_record_carries_correlation_ids(self):
        def configure():
            configure_logging(
                dict_config={
                    "version": 1,
                    "disable_existing_loggers": False,
                    "formatters": {
                        "json": {
                            "()": structlog.stdlib.ProcessorFormatter,
                            "processor": structlog.processors.JSONRenderer(),
                            "foreign_pre_chain": _build_shared_processors(),
                        }
                    },
                    "handlers": {
                        "console": {
                            "class": "logging.StreamHandler",
                            "formatter": "json",
                        }
                    },
                    "root": {"level": "INFO", "handlers": ["console"]},
                }
            )

        def log():
            with Domain(name="Orders").domain_context():
                g.correlation_id = "corr-1"
                get_logger("app.worker").info("order.placed")

        rendered = self._send(log, configure)

        assert rendered["event"] == "order.placed"
        assert rendered["correlation_id"] == "corr-1"


class TestWorkerQueueHandlerPrepare:
    def _record(self, msg, **attrs) -> logging.LogRecord:
        return logging.makeLogRecord({"msg": msg, "args": None, **attrs})

    def test_dict_msg_without_logger_attribute_is_formatted_to_a_string(self):
        handler = _WorkerQueueHandler(queue.Queue())

        prepared = handler.prepare(self._record({"event": "x"}))

        assert prepared.msg == "{'event': 'x'}"

    def test_str_msg_with_logger_attribute_is_formatted_with_its_args(self):
        handler = _WorkerQueueHandler(queue.Queue())

        prepared = handler.prepare(
            self._record(
                "order %s",
                args=("o-1",),
                _logger=logging.getLogger("app"),
                _name="info",
            )
        )

        assert prepared.msg == "order o-1"


class TestWorkerRecordListenerSurvivesABadRecord:
    def test_listener_writes_an_error_and_keeps_reading(self):
        class _FailsOnce(queue.Queue):
            def __init__(self):
                super().__init__()
                self.failed = False

            def get(self, block=True, timeout=None):
                if not self.failed:
                    self.failed = True
                    super().get(block, timeout)
                    raise TypeError("cannot unpickle")
                return super().get(block, timeout)

        captured: list[logging.LogRecord] = []

        class _CapturingHandler(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                captured.append(record)

        root = logging.getLogger()
        saved = list(root.handlers)
        q = _FailsOnce()
        try:
            root.handlers = [_CapturingHandler(level=logging.DEBUG)]
            listener = _build_queue_listener(q)
            q.put(logging.makeLogRecord({"msg": "lost", "levelno": logging.INFO}))
            q.put(logging.makeLogRecord({"msg": "kept", "levelno": logging.INFO}))
            listener.start()
            listener.stop()
        finally:
            root.handlers = saved

        assert [r.getMessage() for r in captured] == [
            "A worker log record could not be read: TypeError('cannot unpickle')",
            "kept",
        ]
        assert captured[0].levelno == logging.ERROR

    def test_dequeue_raises_queue_empty_on_an_empty_queue(self):
        listener = _build_queue_listener(queue.Queue())

        with pytest.raises(queue.Empty):
            listener.dequeue(False)


class TestSupervisorLogQueueLifecycle:
    def test_multi_worker_creates_queue_and_listener(self):
        supervisor = Supervisor(domain_path="d", num_workers=2, test_mode=True)
        at_spawn = []

        def spawn(**kwargs):
            listener = supervisor._queue_listener
            at_spawn.append(
                (supervisor._log_queue, listener, listener._thread is not None)
            )
            return _exited_worker(**kwargs)

        ctx = MagicMock()
        ctx.Queue.side_effect = queue.Queue
        ctx.Process.side_effect = spawn

        _run(supervisor, ctx)

        ctx.Queue.assert_called_once_with(-1)
        log_queue, listener, running = at_spawn[0]
        # The listener runs on the queue while workers spawn.
        assert isinstance(listener, logging.handlers.QueueListener)
        assert listener.queue is log_queue
        assert running is True
        # It is stopped on shutdown.
        assert listener._thread is None
        assert supervisor._queue_listener is None

        assert ctx.Process.call_count == 2
        for call in ctx.Process.call_args_list:
            assert call.kwargs["args"][-1] is log_queue

    def test_listener_stop_failure_is_swallowed(self, caplog):
        supervisor = Supervisor(domain_path="d", num_workers=2, test_mode=True)

        ctx = MagicMock()
        ctx.Queue.side_effect = queue.Queue
        ctx.Process.side_effect = _exited_worker

        mock_listener = MagicMock()
        mock_listener.stop.side_effect = RuntimeError("listener broken")

        with (
            patch(
                "protean.server.supervisor._build_queue_listener",
                return_value=mock_listener,
            ),
            caplog.at_level(logging.WARNING, logger="protean.server.supervisor"),
        ):
            _run(supervisor, ctx)

        mock_listener.stop.assert_called_once()
        assert supervisor.exit_code == 0
        assert "supervisor.queue_listener_stop_failed" in [
            r.getMessage() for r in caplog.records
        ]


class TestQueueListenerDrainsRecords:
    def test_records_on_queue_are_processed_by_handlers(self):
        captured: list[logging.LogRecord] = []

        class _CapturingHandler(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                captured.append(record)

        handler = _CapturingHandler(level=logging.DEBUG)

        q: queue.Queue = queue.Queue(-1)
        listener = logging.handlers.QueueListener(
            q, handler, respect_handler_level=True
        )
        listener.start()
        try:
            # Workers send their records through a QueueHandler.
            qh = logging.handlers.QueueHandler(q)
            record = logging.LogRecord(
                name="protean.server.worker-0",
                level=logging.INFO,
                pathname="",
                lineno=0,
                msg="worker_started",
                args=(),
                exc_info=None,
            )
            qh.emit(record)
        finally:
            listener.stop()

        assert len(captured) == 1
        assert captured[0].name == "protean.server.worker-0"
        assert captured[0].getMessage() == "worker_started"
