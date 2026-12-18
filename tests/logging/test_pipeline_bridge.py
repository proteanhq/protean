import json
import logging
import logging.handlers
import os
import queue
import re
from io import StringIO
from unittest.mock import patch

import pytest
import structlog

from protean.domain import Domain
from protean.integrations.logging import protean_correlation_processor
from protean.utils.globals import g
from protean.utils.logging import (
    _build_shared_processors,
    configure_logging,
    get_logger,
)


class TestStdlibJsonBridge:
    def setup_method(self):
        structlog.reset_defaults()
        root = logging.getLogger()
        root.handlers = []
        root.setLevel(logging.WARNING)

    def test_stdlib_logger_emits_json(self):
        buf = StringIO()

        with patch.dict(os.environ, {}, clear=True):
            configure_logging(level="DEBUG", format="json")

        root = logging.getLogger()
        root.handlers = []
        handler = logging.StreamHandler(buf)
        handler.setLevel(logging.DEBUG)
        # The second configure_logging() call supplies the formatter for the
        # buffer handler.
        with patch.dict(os.environ, {}, clear=True):
            configure_logging(level="DEBUG", format="json")
        handler.setFormatter(root.handlers[0].formatter)
        root.handlers = [handler]

        stdlib_logger = logging.getLogger("protean.test.stdlib_bridge")
        stdlib_logger.setLevel(logging.DEBUG)
        stdlib_logger.info("engine.started", extra={"foo": "bar"})

        output = buf.getvalue().strip()
        assert output, "Expected log output but got empty string"
        record = json.loads(output)

        assert "event" in record
        assert "level" in record
        assert "timestamp" in record

    def test_stdlib_and_structlog_produce_equivalent_json(self):
        stdlib_buf = StringIO()
        structlog_buf = StringIO()

        with patch.dict(os.environ, {}, clear=True):
            configure_logging(level="DEBUG", format="json")

        root = logging.getLogger()
        formatter = root.handlers[0].formatter

        stdlib_handler = logging.StreamHandler(stdlib_buf)
        stdlib_handler.setLevel(logging.DEBUG)
        stdlib_handler.setFormatter(formatter)

        stdlib_logger = logging.getLogger("protean.test.stdlib_equiv")
        stdlib_logger.setLevel(logging.DEBUG)
        stdlib_logger.handlers = [stdlib_handler]
        stdlib_logger.propagate = False
        stdlib_logger.info("engine.started", extra={"foo": "bar"})

        structlog_handler = logging.StreamHandler(structlog_buf)
        structlog_handler.setLevel(logging.DEBUG)
        structlog_handler.setFormatter(formatter)

        structlog_logger_name = "protean.test.structlog_equiv"
        underlying = logging.getLogger(structlog_logger_name)
        underlying.setLevel(logging.DEBUG)
        underlying.handlers = [structlog_handler]
        underlying.propagate = False

        sl = get_logger(structlog_logger_name)
        sl.info("engine.started", foo="bar")

        stdlib_output = stdlib_buf.getvalue().strip()
        structlog_output = structlog_buf.getvalue().strip()

        assert stdlib_output, "Expected stdlib log output"
        assert structlog_output, "Expected structlog log output"

        stdlib_record = json.loads(stdlib_output)
        structlog_record = json.loads(structlog_output)

        # Both must have the same top-level keys
        # (timestamps will differ but keys must be identical)
        assert set(stdlib_record.keys()) & {"event", "level", "timestamp"} == {
            "event",
            "level",
            "timestamp",
        }
        assert set(structlog_record.keys()) & {"event", "level", "timestamp"} == {
            "event",
            "level",
            "timestamp",
        }

        # Both must carry the same event name and level
        assert stdlib_record["level"] == structlog_record["level"]
        assert stdlib_record["event"] == structlog_record["event"]
        assert stdlib_record["foo"] == structlog_record["foo"] == "bar"

    def test_exception_preserves_exc_info_with_kwargs(self):
        buf = StringIO()

        with patch.dict(os.environ, {}, clear=True):
            configure_logging(level="DEBUG", format="json")

        root = logging.getLogger()
        formatter = root.handlers[0].formatter

        handler = logging.StreamHandler(buf)
        handler.setLevel(logging.DEBUG)
        handler.setFormatter(formatter)

        test_logger = logging.getLogger("protean.test.exc_info")
        test_logger.setLevel(logging.DEBUG)
        test_logger.handlers = [handler]
        test_logger.propagate = False

        try:
            raise ValueError("test error")
        except ValueError:
            test_logger.exception("test_event", extra={"key": "value"})

        output = buf.getvalue().strip()
        assert output, "Expected log output with exception"
        record = json.loads(output)

        assert "event" in record
        assert record["key"] == "value"
        # structlog's format_exc_info processor turns the exception into a string.
        output_text = json.dumps(record)
        assert "ValueError" in output_text or "test error" in output_text


_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_ISO_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")


@pytest.fixture
def bare_root(monkeypatch):
    for name in ("PROTEAN_ENV", "ENV", "ENVIRONMENT", "PROTEAN_LOG_LEVEL"):
        monkeypatch.delenv(name, raising=False)
    structlog.reset_defaults()
    root = logging.getLogger()
    root.handlers = []
    root.setLevel(logging.WARNING)


def _err_lines(capsys) -> list[str]:
    return [line for line in capsys.readouterr().err.splitlines() if line]


@pytest.mark.no_test_domain
@pytest.mark.usefixtures("bare_root")
class TestSingleRenderingPass:
    def test_get_logger_and_stdlib_write_flat_json(self, capsys):
        configure_logging(level="INFO", format="json")
        get_logger("app.orders").info("order.placed", order_id="o-1")
        logging.getLogger("app.orders").info("order.placed", extra={"order_id": "o-1"})

        lines = _err_lines(capsys)
        assert len(lines) == 2
        structlog_record, stdlib_record = (json.loads(line) for line in lines)
        for record in (structlog_record, stdlib_record):
            assert record["event"] == "order.placed"
            assert record["order_id"] == "o-1"
            assert record["logger"] == "app.orders"
            assert record["level"] == "info"
        assert structlog_record["filename"] == "test_pipeline_bridge.py"
        assert structlog_record["func_name"] == (
            "test_get_logger_and_stdlib_write_flat_json"
        )
        assert isinstance(structlog_record["lineno"], int)

    def test_get_logger_console_writes_one_timestamp_and_level(self, capsys):
        configure_logging(level="INFO", format="console")
        get_logger("app.orders").info("order.placed", order_id="o-1")

        [line] = _err_lines(capsys)
        plain = _ANSI.sub("", line)
        assert len(_ISO_TIMESTAMP.findall(plain)) == 1
        assert plain.count("[info") == 1
        assert "order.placed" in plain
        assert plain.count("order_id=o-1") == 1
        assert plain.count("filename=") == 1

    def test_get_logger_exception_writes_one_traceback(self, capsys):
        configure_logging(level="INFO", format="json")
        try:
            raise ValueError("boom")
        except ValueError:
            get_logger("app.orders").exception("order.failed", order_id="o-1")

        [line] = _err_lines(capsys)
        record = json.loads(line)
        assert record["event"] == "order.failed"
        assert record["exception"].count("Traceback (most recent call last)") == 1
        assert "ValueError: boom" in record["exception"]

    def test_get_logger_redacts_a_top_level_field(self, capsys):
        configure_logging(level="INFO", format="json", redact=["card"])
        get_logger("app.orders").info("order.paid", card="4111", order_id="o-1")

        [line] = _err_lines(capsys)
        record = json.loads(line)
        assert record["card"] == "[REDACTED]"
        assert record["order_id"] == "o-1"

    def test_caplog_record_holds_the_event_dict(self, caplog):
        configure_logging(level="INFO", format="json")
        # configure_logging() replaced the root handlers, caplog's among them.
        logging.getLogger().addHandler(caplog.handler)
        get_logger("app.orders").info("order.placed", order_id="o-1")

        [record] = [r for r in caplog.records if r.name == "app.orders"]
        assert record.msg["event"] == "order.placed"
        assert record.msg["order_id"] == "o-1"

    def test_chain_ends_in_wrap_for_formatter(self):
        configure_logging(level="INFO", format="json")

        processors = structlog.get_config()["processors"]
        assert processors[-1] is structlog.stdlib.ProcessorFormatter.wrap_for_formatter

    def test_dict_config_chain_ends_in_wrap_for_formatter(self):
        configure_logging(
            dict_config={
                "version": 1,
                "disable_existing_loggers": False,
                "handlers": {"console": {"class": "logging.StreamHandler"}},
                "root": {"level": "INFO", "handlers": ["console"]},
            }
        )

        processors = structlog.get_config()["processors"]
        assert processors[-1] is structlog.stdlib.ProcessorFormatter.wrap_for_formatter

    def test_dict_config_adds_the_correlation_processor_once(self):
        configure_logging(
            dict_config={"version": 1, "disable_existing_loggers": False},
            extra_processors=[protean_correlation_processor],
        )

        processors = structlog.get_config()["processors"]
        assert processors.count(protean_correlation_processor) == 1

    def test_dict_config_get_logger_line_carries_correlation_ids(self, capsys):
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
                        "stream": "ext://sys.stderr",
                    }
                },
                "root": {"level": "INFO", "handlers": ["console"]},
            }
        )
        domain = Domain(name="Orders")

        with domain.domain_context():
            g.correlation_id = "corr-1"
            get_logger("app.orders").info("order.placed")
            logging.getLogger("app.orders").info("order.placed")

        lines = _err_lines(capsys)
        assert len(lines) == 2
        for line in lines:
            record = json.loads(line)
            assert record["event"] == "order.placed"
            assert record["correlation_id"] == "corr-1"
            assert record["causation_id"] == ""

    def test_stock_queue_handler_event_is_written(self, capsys):
        # A stock QueueHandler turns the event dict into a string and keeps the
        # attributes that mark a get_logger() record.
        configure_logging(level="INFO", format="json")
        root = logging.getLogger()
        [protean_handler] = root.handlers
        q: queue.Queue = queue.Queue()
        root.handlers = [logging.handlers.QueueHandler(q)]

        get_logger("app.orders").info("order.placed", order_id="o-1")
        record = q.get_nowait()
        assert isinstance(record.msg, str)
        protean_handler.handle(record)

        [line] = _err_lines(capsys)
        rendered = json.loads(line)
        assert "order.placed" in rendered["event"]
        assert rendered["logger"] == "app.orders"
