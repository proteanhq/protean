# ``Domain.configure_logging`` installs a ``TailSamplingFilter`` on the
# ``protean.access`` stdlib logger, which keeps or drops each event. It also
# appends the redaction processor to the ``foreign_pre_chain`` that the root
# handler's ``ProcessorFormatter`` runs. For security, redaction runs on every
# event that sampling keeps. A dropped event never reaches the renderer.
# Sampling reads ``status`` and ``message_type`` before redaction. Redaction
# then masks the events that sampling keeps.

import logging
from io import StringIO
from unittest.mock import patch

import pytest
import structlog

from protean import Domain

# These tests build and configure their own Domain, so skip the autouse
# `test_domain` fixture that would otherwise initialize a second domain and
# mutate global logging state.
pytestmark = pytest.mark.no_test_domain


@pytest.fixture(autouse=True)
def _reset_logging():
    structlog.reset_defaults()
    root = logging.getLogger()
    access = logging.getLogger("protean.access")
    saved = (
        list(root.filters),
        list(root.handlers),
        root.level,
        list(access.filters),
        access.level,
    )
    root.filters, root.handlers = [], []
    access.filters = []
    yield
    structlog.reset_defaults()
    root.filters, root.handlers = saved[0], saved[1]
    # setLevel() clears the cached effective levels.
    root.setLevel(saved[2])
    access.filters = saved[3]
    access.setLevel(saved[4])


def _configure(sampling: dict) -> StringIO:
    """Set up a domain that redacts ``password`` and samples by ``sampling``.

    Returns:
        The stream of the handler that ``configure_logging`` installed. It
        holds the rendered output, after redaction.
    """
    domain = Domain(name="SamplingRedaction")
    domain.config["logging"] = {"redact": ["password"], "sampling": sampling}
    with patch.dict("os.environ", {}, clear=True):
        domain.configure_logging(level="DEBUG", format="json")

    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    handler = next(h for h in root.handlers if hasattr(h, "stream"))
    buf = StringIO()
    handler.stream = buf

    access = logging.getLogger("protean.access")
    access.setLevel(logging.DEBUG)
    return buf


def _emit_wide_event(level: int, status: str, message_type: str) -> None:
    logging.getLogger("protean.access").log(
        level,
        "access.handler_completed",
        extra={
            "status": status,
            "message_type": message_type,
            "password": "s3cret",
        },
    )


class TestSamplingRedactionInteraction:
    def test_kept_event_is_redacted(self):
        buf = _configure({"enabled": True, "default_rate": 1.0})
        _emit_wide_event(logging.INFO, status="ok", message_type="UpdateProfile")

        output = buf.getvalue()
        assert output, "a kept event should be emitted"
        assert '"sampling_decision": "kept"' in output
        assert "[REDACTED]" in output
        assert "s3cret" not in output

    def test_dropped_event_leaks_nothing(self):
        buf = _configure(
            {"enabled": True, "default_rate": 0.0, "always_keep_errors": True}
        )
        _emit_wide_event(logging.INFO, status="ok", message_type="UpdateProfile")

        output = buf.getvalue()
        assert output == "", "a dropped event must not be emitted at all"
        assert "s3cret" not in output

    def test_always_kept_error_is_still_redacted(self):
        # Sampling keeps every error, even at rate 0.0.
        buf = _configure({"enabled": True, "default_rate": 0.0})
        _emit_wide_event(logging.ERROR, status="failed", message_type="UpdateProfile")

        output = buf.getvalue()
        assert output, "an error event should be force-kept"
        assert "[REDACTED]" in output
        assert "s3cret" not in output
