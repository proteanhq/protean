from unittest.mock import Mock, patch

import pytest

from protean import UnitOfWork
from protean.exceptions import (
    ConfigurationError,
    InvalidOperationError,
    TransactionError,
)

from .elements import Person, PersonRepository


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Person)
    test_domain.register(PersonRepository, part_of=Person)
    test_domain.init(traverse=False)


@pytest.mark.database
@pytest.mark.usefixtures("db")
class TestUnitOfWorkErrorHandling:
    def test_configuration_error_during_commit_is_propagated(self, test_domain):
        repo = test_domain.repository_for(Person)
        person = Person(first_name="John", last_name="Doe")
        repo.add(person)

        with pytest.raises(ConfigurationError, match="Configuration issue"):
            with UnitOfWork() as uow:
                repo = test_domain.repository_for(Person)
                person = Person(first_name="Jane", last_name="Doe")
                repo.add(person)

                for session in uow._sessions.values():
                    session.commit = Mock(
                        side_effect=ConfigurationError("Configuration issue")
                    )

    def test_general_exception_during_commit_raises_transaction_error(
        self, test_domain
    ):
        repo = test_domain.repository_for(Person)
        person = Person(first_name="John", last_name="Doe")
        repo.add(person)

        with pytest.raises(TransactionError) as exc_info, UnitOfWork() as uow:
            repo = test_domain.repository_for(Person)
            person = Person(first_name="Jane", last_name="Doe")
            repo.add(person)

            for session in uow._sessions.values():
                session.commit = Mock(
                    side_effect=RuntimeError("Database connection failed")
                )

        assert "Unit of Work commit failed" in str(exc_info.value)
        assert "Database connection failed" in str(exc_info.value)
        assert exc_info.value.extra_info is not None
        assert exc_info.value.extra_info["original_exception"] == "RuntimeError"
        assert (
            exc_info.value.extra_info["original_message"]
            == "Database connection failed"
        )

    def test_p0001_value_error_from_session_commit_raises_transaction_error(
        self, test_domain
    ):
        """Only the Message DB adapter reads a P0001 error as a version conflict, so this commit fails plainly."""
        raw = "P0001-ERROR:  Wrong expected version: 5 (Stream: s, Stream Version: 0)"
        with pytest.raises(TransactionError) as exc_info:
            with UnitOfWork() as uow:
                repo = test_domain.repository_for(Person)
                repo.add(Person(first_name="Jane", last_name="Doe"))

                for session in uow._sessions.values():
                    session.commit = Mock(side_effect=ValueError(raw))

        assert exc_info.value.extra_info["original_exception"] == "ValueError"
        assert isinstance(exc_info.value.__cause__, ValueError)

    def test_value_error_without_p0001_prefix_raises_transaction_error(
        self, test_domain
    ):
        repo = test_domain.repository_for(Person)
        person = Person(first_name="John", last_name="Doe")
        repo.add(person)

        with pytest.raises(TransactionError) as exc_info:
            with UnitOfWork() as uow:
                repo = test_domain.repository_for(Person)
                person = Person(first_name="Jane", last_name="Doe")
                repo.add(person)

                for session in uow._sessions.values():
                    session.commit = Mock(side_effect=ValueError("boom"))

        assert exc_info.value.extra_info["original_exception"] == "ValueError"
        assert exc_info.value.extra_info["original_message"] == "boom"
        assert isinstance(exc_info.value.__cause__, ValueError)

    def test_exception_during_rollback_is_logged_and_cleanup_still_runs(
        self, test_domain
    ):
        uow = UnitOfWork()
        uow.start()

        # ``rollback()`` reaches only the sessions the Unit of Work has opened.
        session = uow.get_session("default")

        session.rollback = Mock(side_effect=RuntimeError("Rollback failed"))

        with patch("protean.core.unit_of_work.logger") as mock_logger:
            uow.rollback()

            mock_logger.exception.assert_called_once()
            assert "uow.rollback_failed" in str(mock_logger.exception.call_args)

        assert not uow.in_progress
        assert uow._sessions == {}

    def test_rollback_when_uow_not_in_progress_raises_error(self, test_domain):
        uow = UnitOfWork()

        with pytest.raises(
            InvalidOperationError, match="UnitOfWork is not in progress"
        ):
            uow.rollback()

    def test_commit_when_uow_not_in_progress_raises_error(self, test_domain):
        uow = UnitOfWork()

        with pytest.raises(
            InvalidOperationError, match="UnitOfWork is not in progress"
        ):
            uow.commit()
