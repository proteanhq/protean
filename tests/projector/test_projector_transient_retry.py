# Projectors, event handlers and command handlers all run through
# ``protean.utils.mixins.handle``. It reads ``retries``, ``backoff`` and
# ``retry_exceptions`` from each handler's ``meta_``.

from unittest.mock import patch

import pytest

from protean import current_domain
from protean.core.projection import BaseProjection
from protean.core.projector import BaseProjector, on
from protean.exceptions import TransactionError
from protean.fields import Identifier, String

from .elements import Registered, User


class UserReport(BaseProjection):
    user_id: Identifier(identifier=True)
    name: String()


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.register(User)
    test_domain.register(Registered, part_of=User)
    test_domain.register(UserReport)


def _event():
    return Registered(user_id="1", email="john@example.com", name="John")


class TestProjectorTransientRetry:
    @patch("protean.utils.mixins.time.sleep")
    def test_projector_retries_on_transient_then_succeeds(
        self, mock_sleep, test_domain
    ):
        attempts = 0

        class ReportProjector(BaseProjector):
            @on(Registered)
            def on_registered(self, event: Registered):
                nonlocal attempts
                attempts += 1
                if attempts == 1:
                    raise ConnectionError("transient")

        test_domain.register(
            ReportProjector,
            projector_for=UserReport,
            aggregates=[User],
            retries=2,
        )
        test_domain.init(traverse=False)

        ReportProjector._handle(_event())

        assert attempts == 2
        mock_sleep.assert_called_once()

    @patch("protean.utils.mixins.time.sleep")
    def test_projector_retries_via_domain_toggle(self, mock_sleep, test_domain):
        test_domain.config["server"]["transient_retry"]["enabled"] = True
        attempts = 0

        class ReportProjector(BaseProjector):
            @on(Registered)
            def on_registered(self, event: Registered):
                nonlocal attempts
                attempts += 1
                if attempts == 1:
                    raise ConnectionError("transient")

        test_domain.register(
            ReportProjector, projector_for=UserReport, aggregates=[User]
        )
        test_domain.init(traverse=False)

        ReportProjector._handle(_event())

        assert attempts == 2
        mock_sleep.assert_called_once()

    @patch("protean.utils.mixins.time.sleep")
    def test_projector_retry_exceptions_cover_transaction_error(
        self, mock_sleep, test_domain
    ):
        # The database raises ``TransactionError`` on a primary-key conflict.
        # ``protean.utils.mixins.handle`` has a separate retry for
        # ``ExpectedVersionError``. It retries ``TransactionError`` only when
        # ``retry_exceptions`` lists it.
        attempts = 0

        class ReportProjector(BaseProjector):
            @on(Registered)
            def on_registered(self, event: Registered):
                nonlocal attempts
                attempts += 1
                if attempts == 1:
                    raise TransactionError("duplicate key")

        test_domain.register(
            ReportProjector,
            projector_for=UserReport,
            aggregates=[User],
            retries=4,
            retry_exceptions=["protean.exceptions.TransactionError"],
        )
        test_domain.init(traverse=False)

        ReportProjector._handle(_event())

        assert attempts == 2
        mock_sleep.assert_called_once()

    @patch("protean.utils.mixins.time.sleep")
    def test_transaction_error_not_retried_without_override(
        self, mock_sleep, test_domain
    ):
        """``TransactionError`` is outside the default transient set, so it propagates."""
        attempts = 0

        class ReportProjector(BaseProjector):
            @on(Registered)
            def on_registered(self, event: Registered):
                nonlocal attempts
                attempts += 1
                raise TransactionError("duplicate key")

        test_domain.register(
            ReportProjector,
            projector_for=UserReport,
            aggregates=[User],
            retries=4,
        )
        test_domain.init(traverse=False)

        with pytest.raises(TransactionError):
            ReportProjector._handle(_event())

        assert attempts == 1
        mock_sleep.assert_not_called()

    @patch("protean.utils.mixins.time.sleep")
    def test_failed_attempt_rolls_back_partial_write(self, mock_sleep, test_domain):
        """Each attempt runs in a fresh Unit of Work, so a failed attempt's write rolls back."""
        attempts = 0

        class ReportProjector(BaseProjector):
            @on(Registered)
            def on_registered(self, event: Registered):
                nonlocal attempts
                attempts += 1
                repo = current_domain.repository_for(UserReport)
                if attempts == 1:
                    repo.add(UserReport(user_id="leftover", name="partial"))
                    raise TransactionError("failure after a partial write")
                repo.add(UserReport(user_id=event.user_id, name=event.name))

        test_domain.register(
            ReportProjector,
            projector_for=UserReport,
            aggregates=[User],
            retries=3,
            retry_exceptions=["protean.exceptions.TransactionError"],
        )
        test_domain.init(traverse=False)

        ReportProjector._handle(_event())

        assert attempts == 2
        mock_sleep.assert_called_once()

        reports = current_domain.repository_for(UserReport).query.all().items
        assert len(reports) == 1
        assert reports[0].user_id == "1"
        assert reports[0].name == "John"
