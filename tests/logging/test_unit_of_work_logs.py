import logging
from unittest.mock import MagicMock

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import TransactionError
from protean.fields import Identifier, String


class Account(BaseAggregate):
    account_id = Identifier(identifier=True)
    name = String(required=True)


class TestUoWCommitFailedLogs:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Account)
        test_domain.init(traverse=False)

    def test_commit_value_error_logs_with_exc_info(self, test_domain, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.core.unit_of_work"):
            uow = UnitOfWork()
            uow.start()

            mock_session = MagicMock()
            mock_session.commit.side_effect = ValueError("bad value")
            uow._sessions["default"] = mock_session

            with pytest.raises(TransactionError):
                uow.commit()

        commit_failed_records = [
            r for r in caplog.records if "uow.commit_failed" in r.getMessage()
        ]
        assert len(commit_failed_records) >= 1, (
            f"Expected at least one 'uow.commit_failed' record, "
            f"got records: {[r.getMessage() for r in caplog.records]}"
        )
        record = commit_failed_records[0]
        assert record.levelname == "ERROR"
        assert record.exc_info is not None, "exc_info must be populated for stack trace"

    def test_commit_general_exception_logs_with_exc_info(self, test_domain, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.core.unit_of_work"):
            uow = UnitOfWork()
            uow.start()

            mock_session = MagicMock()
            mock_session.commit.side_effect = RuntimeError("connection lost")
            uow._sessions["default"] = mock_session

            with pytest.raises(TransactionError):
                uow.commit()

        commit_failed_records = [
            r for r in caplog.records if "uow.commit_failed" in r.getMessage()
        ]
        assert len(commit_failed_records) >= 1, (
            f"Expected at least one 'uow.commit_failed' record, "
            f"got records: {[r.getMessage() for r in caplog.records]}"
        )
        record = commit_failed_records[0]
        assert record.levelname == "ERROR"
        assert record.exc_info is not None, "exc_info must be populated for stack trace"


class TestUoWRollbackFailedLogs:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Account)
        test_domain.init(traverse=False)

    def test_rollback_failure_logs_with_exc_info(self, test_domain, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.core.unit_of_work"):
            uow = UnitOfWork()
            uow.start()

            mock_session = MagicMock()
            mock_session.rollback.side_effect = RuntimeError("rollback connection lost")
            uow._sessions["default"] = mock_session

            uow.rollback()

        rollback_failed_records = [
            r for r in caplog.records if "uow.rollback_failed" in r.getMessage()
        ]
        assert len(rollback_failed_records) >= 1, (
            f"Expected at least one 'uow.rollback_failed' record, "
            f"got records: {[r.getMessage() for r in caplog.records]}"
        )
        record = rollback_failed_records[0]
        assert record.levelname == "ERROR"
        assert record.exc_info is not None, "exc_info must be populated for stack trace"
