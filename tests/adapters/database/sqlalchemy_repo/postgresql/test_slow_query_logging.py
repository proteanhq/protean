"""Smoke-test slow-query logging on PostgreSQL.

``sqlite/test_slow_query_logging.py`` covers DEBUG logging, truncation and
correlation in full.
"""

from __future__ import annotations

import logging

import pytest
from sqlalchemy import text

from tests.shared import provider_adapter

SLOW_QUERY_LOGGER = "protean.adapters.database.sqlalchemy.slow_query"


@pytest.mark.postgresql
class TestSlowQueryWarningEmittedPostgres:
    @pytest.fixture(autouse=True)
    def lower_threshold(self, test_domain):
        test_domain.config["logging"]["slow_query_threshold_ms"] = 0

    def test_slow_query_warning_emitted_postgres(self, test_domain, caplog):
        with caplog.at_level(logging.DEBUG, logger=SLOW_QUERY_LOGGER):
            provider = provider_adapter(test_domain, "default")
            with provider._engine.connect() as conn:
                conn.execute(text("SELECT 1"))

        slow = [r for r in caplog.records if r.name == SLOW_QUERY_LOGGER]
        assert len(slow) >= 1
        record = slow[0]
        assert record.levelno == logging.WARNING
        assert record.threshold_ms == 0
        assert record.duration_ms > 0
        assert "SELECT 1" in record.statement
