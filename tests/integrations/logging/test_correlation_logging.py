import logging

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.fields import Identifier, String
from protean.integrations.logging import (
    ProteanCorrelationFilter,
    protean_correlation_processor,
)
from protean.utils.eventing import (
    DomainMeta,
    Message,
    MessageHeaders,
    Metadata,
)
from protean.utils.globals import g
from protean.utils.mixins import handle


class Widget(BaseAggregate):
    widget_id = Identifier(identifier=True)
    name = String(required=True)


class CreateWidget(BaseCommand):
    widget_id = Identifier(identifier=True)
    name = String(required=True)


_captured: dict = {}


class WidgetCommandHandler(BaseCommandHandler):
    @handle(CreateWidget)
    def create(self, command: CreateWidget) -> None:
        # The correlation context exists only while the handler runs, so the handler
        # applies the filter itself.
        filt = ProteanCorrelationFilter()
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="",
            lineno=0,
            msg="inside handler",
            args=(),
            exc_info=None,
        )
        filt.filter(record)
        _captured["cmd_correlation_id"] = record.correlation_id  # type: ignore[attr-defined]
        _captured["cmd_causation_id"] = record.causation_id  # type: ignore[attr-defined]

        widget = Widget(widget_id=command.widget_id, name=command.name)
        from protean.utils.globals import current_domain

        current_domain.repository_for(Widget).add(widget)


class TestCorrelationFilterNoContext:
    @pytest.mark.no_test_domain
    def test_no_domain_context(self):
        filt = ProteanCorrelationFilter()
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="",
            lineno=0,
            msg="hello",
            args=(),
            exc_info=None,
        )
        result = filt.filter(record)

        assert result is True
        assert record.correlation_id == ""  # type: ignore[attr-defined]
        assert record.causation_id == ""  # type: ignore[attr-defined]

    def test_no_message_in_context(self, test_domain):
        filt = ProteanCorrelationFilter()
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="",
            lineno=0,
            msg="hello",
            args=(),
            exc_info=None,
        )
        g.pop("message_in_context", None)

        result = filt.filter(record)

        assert result is True
        assert record.correlation_id == ""  # type: ignore[attr-defined]
        assert record.causation_id == ""  # type: ignore[attr-defined]


class TestCorrelationFilterWithContext:
    def test_extracts_correlation_and_causation(self, test_domain):
        msg = Message(
            data={"widget_id": "w-1", "name": "Sprocket"},
            metadata=Metadata(
                headers=MessageHeaders(id="msg-001", type="Test.CreateWidget.v1"),
                domain=DomainMeta(
                    kind="COMMAND",
                    correlation_id="corr-abc",
                    causation_id="cause-xyz",
                ),
            ),
        )
        g.message_in_context = msg

        filt = ProteanCorrelationFilter()
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="",
            lineno=0,
            msg="processing",
            args=(),
            exc_info=None,
        )
        result = filt.filter(record)

        assert result is True
        assert record.correlation_id == "corr-abc"  # type: ignore[attr-defined]
        assert record.causation_id == "cause-xyz"  # type: ignore[attr-defined]

        g.pop("message_in_context", None)

    def test_none_causation_becomes_empty_string(self, test_domain):
        msg = Message(
            data={},
            metadata=Metadata(
                headers=MessageHeaders(id="msg-002", type="Test.Foo.v1"),
                domain=DomainMeta(
                    kind="COMMAND",
                    correlation_id="corr-123",
                    causation_id=None,
                ),
            ),
        )
        g.message_in_context = msg

        filt = ProteanCorrelationFilter()
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="",
            lineno=0,
            msg="root command",
            args=(),
            exc_info=None,
        )
        filt.filter(record)

        assert record.correlation_id == "corr-123"  # type: ignore[attr-defined]
        assert record.causation_id == ""  # type: ignore[attr-defined]

        g.pop("message_in_context", None)

    def test_message_without_domain_meta(self, test_domain):
        msg = Message(
            data={},
            metadata=Metadata(
                headers=MessageHeaders(id="msg-003", type="Test.Bar.v1"),
                domain=None,
            ),
        )
        g.message_in_context = msg

        filt = ProteanCorrelationFilter()
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="",
            lineno=0,
            msg="no domain meta",
            args=(),
            exc_info=None,
        )
        filt.filter(record)

        assert record.correlation_id == ""  # type: ignore[attr-defined]
        assert record.causation_id == ""  # type: ignore[attr-defined]

        g.pop("message_in_context", None)


class TestStructlogProcessorNoContext:
    @pytest.mark.no_test_domain
    def test_no_domain_context(self):
        event_dict: dict = {"event": "hello"}
        result = protean_correlation_processor(None, "info", event_dict)

        assert result["correlation_id"] == ""
        assert result["causation_id"] == ""

    def test_no_message_in_context(self, test_domain):
        g.pop("message_in_context", None)

        event_dict: dict = {"event": "hello"}
        result = protean_correlation_processor(None, "info", event_dict)

        assert result["correlation_id"] == ""
        assert result["causation_id"] == ""


class TestStructlogProcessorWithContext:
    def test_extracts_correlation_and_causation(self, test_domain):
        msg = Message(
            data={},
            metadata=Metadata(
                headers=MessageHeaders(id="msg-010", type="Test.Cmd.v1"),
                domain=DomainMeta(
                    kind="COMMAND",
                    correlation_id="struct-corr-1",
                    causation_id="struct-cause-1",
                ),
            ),
        )
        g.message_in_context = msg

        event_dict: dict = {"event": "working"}
        result = protean_correlation_processor(None, "info", event_dict)

        assert result["correlation_id"] == "struct-corr-1"
        assert result["causation_id"] == "struct-cause-1"
        assert result["event"] == "working"

        g.pop("message_in_context", None)

    def test_none_causation_becomes_empty_string(self, test_domain):
        msg = Message(
            data={},
            metadata=Metadata(
                headers=MessageHeaders(id="msg-011", type="Test.Cmd.v1"),
                domain=DomainMeta(
                    kind="COMMAND",
                    correlation_id="struct-corr-2",
                    causation_id=None,
                ),
            ),
        )
        g.message_in_context = msg

        event_dict: dict = {"event": "root"}
        result = protean_correlation_processor(None, "info", event_dict)

        assert result["correlation_id"] == "struct-corr-2"
        assert result["causation_id"] == ""

        g.pop("message_in_context", None)


class TestDomainConfigureLogging:
    def test_adds_filter_to_root_logger(self, test_domain):
        root = logging.getLogger()
        root.filters = [
            f for f in root.filters if not isinstance(f, ProteanCorrelationFilter)
        ]
        assert not any(isinstance(f, ProteanCorrelationFilter) for f in root.filters)

        test_domain.configure_logging(level="WARNING")

        assert any(isinstance(f, ProteanCorrelationFilter) for f in root.filters)

    def test_idempotent_on_repeated_calls(self, test_domain):
        root = logging.getLogger()
        root.filters = [
            f for f in root.filters if not isinstance(f, ProteanCorrelationFilter)
        ]

        test_domain.configure_logging(level="WARNING")
        test_domain.configure_logging(level="WARNING")

        correlation_filters = [
            f for f in root.filters if isinstance(f, ProteanCorrelationFilter)
        ]
        assert len(correlation_filters) == 1

    def test_forwards_kwargs_to_configure_logging(self, test_domain):
        test_domain.configure_logging(level="ERROR")
        root = logging.getLogger()
        assert root.level == logging.ERROR

    def test_structlog_pipeline_includes_correlation_processor(self, test_domain):
        import structlog

        test_domain.configure_logging(level="WARNING")

        config = structlog.get_config()
        processors = config.get("processors", [])
        assert len(processors) > 0
        assert protean_correlation_processor in processors
        # The renderer is the last processor.
        proc_index = processors.index(protean_correlation_processor)
        assert proc_index < len(processors) - 1


class TestEndToEndCorrelationInLogs:
    def test_correlation_id_visible_during_command_handling(self, test_domain):
        test_domain.register(Widget)
        test_domain.register(CreateWidget, part_of=Widget)
        test_domain.register(WidgetCommandHandler, part_of=Widget)
        test_domain.init(traverse=False)

        _captured.clear()

        test_domain.process(
            CreateWidget(widget_id="w-100", name="Gizmo"),
            asynchronous=False,
            correlation_id="e2e-corr-id",
        )

        assert _captured["cmd_correlation_id"] == "e2e-corr-id"

    def test_auto_generated_correlation_id_visible(self, test_domain):
        test_domain.register(Widget)
        test_domain.register(CreateWidget, part_of=Widget)
        test_domain.register(WidgetCommandHandler, part_of=Widget)
        test_domain.init(traverse=False)

        _captured.clear()

        test_domain.process(
            CreateWidget(widget_id="w-300", name="Gadget"),
            asynchronous=False,
        )

        assert _captured["cmd_correlation_id"] != ""
        assert len(_captured["cmd_correlation_id"]) > 0


class TestFilterWithFormatter:
    def test_formatter_can_reference_correlation_id(self, test_domain):
        msg = Message(
            data={},
            metadata=Metadata(
                headers=MessageHeaders(id="msg-fmt", type="Test.Fmt.v1"),
                domain=DomainMeta(
                    kind="COMMAND",
                    correlation_id="fmt-corr",
                    causation_id="fmt-cause",
                ),
            ),
        )
        g.message_in_context = msg

        formatter = logging.Formatter(
            "%(message)s | corr=%(correlation_id)s | cause=%(causation_id)s"
        )
        filt = ProteanCorrelationFilter()

        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="",
            lineno=0,
            msg="formatted",
            args=(),
            exc_info=None,
        )
        filt.filter(record)
        output = formatter.format(record)

        assert "corr=fmt-corr" in output
        assert "cause=fmt-cause" in output

        g.pop("message_in_context", None)

    @pytest.mark.no_test_domain
    def test_formatter_safe_without_context(self):
        formatter = logging.Formatter(
            "%(message)s | corr=%(correlation_id)s | cause=%(causation_id)s"
        )
        filt = ProteanCorrelationFilter()

        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="",
            lineno=0,
            msg="no context",
            args=(),
            exc_info=None,
        )
        filt.filter(record)
        # Formatting succeeds because the filter sets both fields to empty strings.
        output = formatter.format(record)

        assert "corr=" in output
        assert "cause=" in output
