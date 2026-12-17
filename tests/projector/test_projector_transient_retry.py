# Projectors, event handlers and command handlers all run through
# ``protean.utils.mixins.handle``. It reads ``retries``, ``backoff`` and
# ``retry_exceptions`` from each handler's ``meta_``.

from unittest.mock import patch

import pytest

from protean import Projection, Projector, current_domain
from protean.core.projector import on
from protean.exceptions import TransactionError
from protean.fields import Identifier, String

from .elements import Registered, User


class UserReport(Projection):
    user_id: Identifier(identifier=True)
    name: String()


attempts: list[str] = []


class ReportProjectorWithTwoRetries(
    Projector,
    projector_for=UserReport,
    aggregates=[User],
    retries=2,
):
    @on(Registered)
    def on_registered(self, event: Registered):
        attempts.append(event.user_id)
        if len(attempts) == 1:
            raise ConnectionError("transient")


class ReportProjector(Projector, projector_for=UserReport, aggregates=[User]):
    @on(Registered)
    def on_registered(self, event: Registered):
        attempts.append(event.user_id)
        if len(attempts) == 1:
            raise ConnectionError("transient")


class ReportProjectorRetryingTransactionError(
    Projector,
    projector_for=UserReport,
    aggregates=[User],
    retries=4,
    retry_exceptions=["protean.exceptions.TransactionError"],
):
    @on(Registered)
    def on_registered(self, event: Registered):
        attempts.append(event.user_id)
        if len(attempts) == 1:
            raise TransactionError("duplicate key")


class ReportProjectorWithFourRetries(
    Projector,
    projector_for=UserReport,
    aggregates=[User],
    retries=4,
):
    @on(Registered)
    def on_registered(self, event: Registered):
        attempts.append(event.user_id)
        raise TransactionError("duplicate key")


class ReportProjectorWithPartialWrite(
    Projector,
    projector_for=UserReport,
    aggregates=[User],
    retries=3,
    retry_exceptions=["protean.exceptions.TransactionError"],
):
    @on(Registered)
    def on_registered(self, event: Registered):
        attempts.append(event.user_id)
        repo = current_domain.repository_for(UserReport)
        if len(attempts) == 1:
            repo.add(UserReport(user_id="leftover", name="partial"))
            raise TransactionError("failure after a partial write")
        repo.add(UserReport(user_id=event.user_id, name=event.name))


@pytest.fixture(autouse=True)
def register(test_domain):
    attempts.clear()
    test_domain.register(User)
    test_domain.register(Registered)
    test_domain.register(UserReport)


def _event():
    return Registered(user_id="1", email="john@example.com", name="John")


class TestProjectorTransientRetry:
    @patch("protean.utils.mixins.time.sleep")
    def test_projector_retries_on_transient_then_succeeds(
        self, mock_sleep, test_domain
    ):
        test_domain.register(ReportProjectorWithTwoRetries)
        test_domain.init(traverse=False)

        ReportProjectorWithTwoRetries._handle(_event())

        assert len(attempts) == 2
        mock_sleep.assert_called_once()

    @patch("protean.utils.mixins.time.sleep")
    def test_projector_retries_via_domain_toggle(self, mock_sleep, test_domain):
        test_domain.config["server"]["transient_retry"]["enabled"] = True

        test_domain.register(ReportProjector)
        test_domain.init(traverse=False)

        ReportProjector._handle(_event())

        assert len(attempts) == 2
        mock_sleep.assert_called_once()

    @patch("protean.utils.mixins.time.sleep")
    def test_projector_retry_exceptions_cover_transaction_error(
        self, mock_sleep, test_domain
    ):
        # The database raises ``TransactionError`` on a primary-key conflict.
        # ``protean.utils.mixins.handle`` has a separate retry for
        # ``ExpectedVersionError``. It retries ``TransactionError`` only when
        # ``retry_exceptions`` lists it.
        test_domain.register(ReportProjectorRetryingTransactionError)
        test_domain.init(traverse=False)

        ReportProjectorRetryingTransactionError._handle(_event())

        assert len(attempts) == 2
        mock_sleep.assert_called_once()

    @patch("protean.utils.mixins.time.sleep")
    def test_transaction_error_not_retried_without_override(
        self, mock_sleep, test_domain
    ):
        """``TransactionError`` is outside the default transient set, so it propagates."""
        test_domain.register(ReportProjectorWithFourRetries)
        test_domain.init(traverse=False)

        with pytest.raises(TransactionError):
            ReportProjectorWithFourRetries._handle(_event())

        assert len(attempts) == 1
        mock_sleep.assert_not_called()

    @patch("protean.utils.mixins.time.sleep")
    def test_failed_attempt_rolls_back_partial_write(self, mock_sleep, test_domain):
        """Each attempt runs in a fresh Unit of Work, so a failed attempt's write rolls back."""
        test_domain.register(ReportProjectorWithPartialWrite)
        test_domain.init(traverse=False)

        ReportProjectorWithPartialWrite._handle(_event())

        assert len(attempts) == 2
        mock_sleep.assert_called_once()

        reports = current_domain.repository_for(UserReport).query.all().items
        assert len(reports) == 1
        assert reports[0].user_id == "1"
        assert reports[0].name == "John"
