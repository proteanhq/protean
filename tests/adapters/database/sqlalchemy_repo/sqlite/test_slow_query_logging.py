from __future__ import annotations

import logging

import pytest
from sqlalchemy import event, text

from protean.adapters.database import sqlalchemy as sqlalchemy_adapter
from protean.integrations.logging import ProteanCorrelationFilter
from protean.utils.eventing import (
    DomainMeta,
    Message,
    MessageHeaders,
    Metadata,
)
from protean.utils.globals import g
from tests.shared import provider_adapter

SLOW_QUERY_LOGGER = "protean.adapters.database.sqlalchemy.slow_query"
QUERY_LOGGER = "protean.adapters.database.sqlalchemy.query"
ADAPTER_LOGGER = "protean.adapters.database.sqlalchemy"


def _slow_query_records(caplog) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == SLOW_QUERY_LOGGER]


def _query_records(caplog) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == QUERY_LOGGER]


def _run_trivial_query(test_domain) -> None:
    provider = provider_adapter(test_domain, "default")
    with provider._engine.connect() as conn:
        conn.execute(text("SELECT 1"))


@pytest.mark.sqlite
class TestSlowQueryWarningEmitted:
    @pytest.fixture(autouse=True)
    def lower_threshold(self, test_domain):
        test_domain.config["logging"]["slow_query_threshold_ms"] = 0

    def test_slow_query_warning_emitted(self, test_domain, caplog):
        with caplog.at_level(logging.DEBUG, logger=SLOW_QUERY_LOGGER):
            _run_trivial_query(test_domain)

        slow = _slow_query_records(caplog)
        assert len(slow) >= 1
        record = slow[0]
        assert record.levelno == logging.WARNING
        assert record.threshold_ms == 0
        assert record.duration_ms > 0
        assert "SELECT 1" in record.statement


@pytest.mark.sqlite
class TestFastQueryNoWarning:
    @pytest.fixture(autouse=True)
    def raise_threshold(self, test_domain):
        test_domain.config["logging"]["slow_query_threshold_ms"] = 10_000

    def test_fast_query_no_warning(self, test_domain, caplog):
        with caplog.at_level(logging.WARNING, logger=SLOW_QUERY_LOGGER):
            _run_trivial_query(test_domain)

        assert _slow_query_records(caplog) == []


@pytest.mark.sqlite
class TestDebugQueryLogging:
    @pytest.fixture(autouse=True)
    def raise_threshold(self, test_domain):
        test_domain.config["logging"]["slow_query_threshold_ms"] = 10_000

    def test_debug_query_logging(self, test_domain, caplog):
        with caplog.at_level(logging.DEBUG, logger=QUERY_LOGGER):
            _run_trivial_query(test_domain)

        debug = _query_records(caplog)
        assert len(debug) >= 1
        record = debug[0]
        assert record.levelno == logging.DEBUG
        assert record.threshold_ms == 10_000
        assert record.duration_ms >= 0
        assert "SELECT 1" in record.statement


@pytest.mark.sqlite
class TestStatementTruncation:
    @pytest.fixture(autouse=True)
    def configure_truncation(self, test_domain):
        test_domain.config["logging"]["slow_query_threshold_ms"] = 0
        test_domain.config["logging"]["slow_query_truncate_chars"] = 100

    def test_statement_truncation(self, test_domain, caplog):
        long_predicate = " OR ".join("1 = 1" for _ in range(400))
        big_sql = f"SELECT 1 WHERE {long_predicate}"
        assert len(big_sql) > 1000

        with caplog.at_level(logging.DEBUG, logger=SLOW_QUERY_LOGGER):
            provider = provider_adapter(test_domain, "default")
            with provider._engine.connect() as conn:
                conn.execute(text(big_sql))

        slow = _slow_query_records(caplog)
        assert len(slow) >= 1
        record = slow[0]
        assert record.statement.endswith("...")
        assert len(record.statement) == 100 + len("...")


@pytest.mark.sqlite
class TestSlowQueryIncludesCorrelationId:
    @pytest.fixture(autouse=True)
    def install_filter(self, test_domain):
        test_domain.config["logging"]["slow_query_threshold_ms"] = 0
        # ``Domain.configure_logging()`` puts the filter on the root logger.
        # Caplog captures records before the root logger's filters run, so the
        # test puts the filter on the slow-query logger.
        slow_logger = logging.getLogger(SLOW_QUERY_LOGGER)
        filt = ProteanCorrelationFilter()
        slow_logger.addFilter(filt)
        try:
            yield
        finally:
            slow_logger.removeFilter(filt)

    def test_slow_query_includes_correlation_id(self, test_domain, caplog):
        msg = Message(
            data={},
            metadata=Metadata(
                headers=MessageHeaders(id="msg-sql", type="Test.Q.v1"),
                domain=DomainMeta(
                    kind="COMMAND",
                    correlation_id="corr-sql-42",
                    causation_id="cause-sql-42",
                ),
            ),
        )
        g.message_in_context = msg
        try:
            with caplog.at_level(logging.DEBUG, logger=SLOW_QUERY_LOGGER):
                _run_trivial_query(test_domain)
        finally:
            g.pop("message_in_context", None)

        slow = _slow_query_records(caplog)
        assert len(slow) >= 1
        assert slow[0].correlation_id == "corr-sql-42"
        assert slow[0].causation_id == "cause-sql-42"


@pytest.mark.sqlite
class TestHelperFunctions:
    """Carry the ``sqlite`` marker with the rest of the adapter tests.

    The module imports the SQLAlchemy adapter. The parent conftest builds a
    SQLite schema.
    """

    def test_truncate_statement_noop_when_within_limit(self):
        assert sqlalchemy_adapter._truncate_statement("SELECT 1", 100) == "SELECT 1"

    def test_truncate_statement_disabled_with_zero(self):
        long = "x" * 200
        assert sqlalchemy_adapter._truncate_statement(long, 0) == long

    def test_truncate_statement_appends_ellipsis(self):
        truncated = sqlalchemy_adapter._truncate_statement("x" * 200, 10)
        assert truncated == "xxxxxxxxxx..."


@pytest.mark.sqlite
class TestQueryTimingGuards:
    @pytest.fixture(autouse=True)
    def lower_threshold(self, test_domain):
        test_domain.config["logging"]["slow_query_threshold_ms"] = 0

    def test_a_query_with_no_recorded_start_is_not_logged(self, test_domain, caplog):
        engine = provider_adapter(test_domain, "default")._engine

        def drop_start_time(conn, cursor, statement, parameters, context, many):
            conn.info.pop(sqlalchemy_adapter._QUERY_START_KEY, None)

        event.listen(engine, "before_cursor_execute", drop_start_time)
        try:
            with caplog.at_level(logging.DEBUG, logger=SLOW_QUERY_LOGGER):
                with engine.connect() as conn:
                    assert conn.execute(text("SELECT 1")).scalar() == 1
        finally:
            event.remove(engine, "before_cursor_execute", drop_start_time)

        assert _slow_query_records(caplog) == []

    def test_a_logging_failure_does_not_fail_the_query(
        self, test_domain, caplog, monkeypatch
    ):
        def failing_log(statement, parameters, duration_ms):
            raise RuntimeError("log handler failed")

        monkeypatch.setattr(sqlalchemy_adapter, "_maybe_log_query", failing_log)
        engine = provider_adapter(test_domain, "default")._engine

        with caplog.at_level(logging.DEBUG, logger=ADAPTER_LOGGER):
            with engine.connect() as conn:
                assert conn.execute(text("SELECT 1")).scalar() == 1

        failures = [
            r
            for r in caplog.records
            if r.name == ADAPTER_LOGGER
            and r.getMessage() == "slow_query_log_emission_failed"
        ]
        assert failures
        assert failures[0].exc_info is not None
