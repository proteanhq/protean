"""Regression tests for the cost that the logging processor chain adds to each record.

A micro-benchmark of the configured JSON path, with output redirected to
memory, measured these costs:

- An emitted INFO record costs about 18 us per call. The bridge from structlog
  to the stdlib ``ProcessorFormatter`` takes that time.
- A record below the level threshold (``debug()`` at level INFO) costs about
  1 us per call. ``filter_by_level`` is the first processor and drops the
  record before ``CallsiteParameterAdder`` and the renderer run.
  ``structlog.stdlib.BoundLogger`` does not stop early on its own, so the
  processor order sets the cost.
- Redaction, tail sampling and OTel injection join the chain only when
  enabled, so a default domain pays for none of them.

A dropped debug record costs about 1 us, so production code can make many debug
calls at low cost. The tests check the processor order. They also check the
filter on a logger of their own. A test that logged through a shared logger
failed at random. It failed only in the full suite on Python 3.14, where other
tests change the level of that logger.
"""

import logging

import pytest
import structlog

from protean.integrations.logging import ProteanRedactionFilter
from protean.utils.logging import configure_logging, get_logger

pytestmark = pytest.mark.no_test_domain


@pytest.fixture(autouse=True)
def _reset_logging():
    structlog.reset_defaults()
    root = logging.getLogger()
    saved = (list(root.filters), list(root.handlers), root.level)
    root.filters, root.handlers = [], []
    yield
    structlog.reset_defaults()
    root.filters, root.handlers = saved[0], saved[1]
    root.setLevel(saved[2])


def _processor_names() -> list[str]:
    return [
        getattr(p, "__name__", type(p).__name__)
        for p in structlog.get_config()["processors"]
    ]


class TestHotPathSuppression:
    def test_level_filter_precedes_the_expensive_processors(self):
        # If a change moves or removes the level filter, a suppressed record also
        # runs the callsite processor.
        configure_logging(level="INFO", format="json")
        names = _processor_names()

        assert names[0] == "filter_by_level", (
            f"filter_by_level must be the first processor, got order: {names}"
        )
        level_idx = names.index("filter_by_level")
        assert level_idx < names.index("CallsiteParameterAdder"), (
            "the costly CallsiteParameterAdder must run after the level filter "
            "so it is skipped for dropped records"
        )

    def test_head_filter_drops_below_threshold_records(self):
        # The test sets the level of this logger itself. A change that another
        # test made to global logging state then cannot alter the result.
        logger = logging.getLogger("protean.tests.hotpath.isolated")
        logger.setLevel(logging.INFO)

        with pytest.raises(structlog.DropEvent):
            structlog.stdlib.filter_by_level(logger, "debug", {"event": "dropped"})

        kept = structlog.stdlib.filter_by_level(logger, "info", {"event": "kept"})
        assert kept == {"event": "kept"}

    def test_suppressed_get_logger_call_reaches_no_handler(self):
        configure_logging(level="INFO", format="json")
        seen: list[logging.LogRecord] = []
        logging.getLogger().handlers[0].addFilter(lambda r: seen.append(r) or False)
        logger_name = "protean.tests.hotpath.get_logger"
        logging.getLogger(logger_name).setLevel(logging.INFO)

        get_logger(logger_name).debug("dropped")
        get_logger(logger_name).info("kept")

        assert [r.msg["event"] for r in seen] == ["kept"]

    def test_default_path_installs_no_redaction_filter(self):
        # Without a redact list, the default path spends no time masking records.
        configure_logging(level="INFO", format="json")
        root = logging.getLogger()
        assert not any(isinstance(f, ProteanRedactionFilter) for f in root.filters)
