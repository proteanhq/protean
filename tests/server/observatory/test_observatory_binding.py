import inspect
import logging
from unittest.mock import patch

import pytest

from protean.server.observatory import Observatory


def _run(domains, host):
    """Call ``Observatory.run`` with ``uvicorn.run`` patched out, so no server starts."""
    obs = Observatory(domains=domains)
    with patch("protean.server.observatory.uvicorn.run"):
        obs.run(host=host)


class TestObservatoryBinding:
    def test_run_defaults_to_loopback(self):
        assert inspect.signature(Observatory.run).parameters["host"].default == (
            "127.0.0.1"
        )

    def test_cli_default_host_is_loopback(self):
        from protean.cli.observatory import observatory

        assert inspect.signature(observatory).parameters["host"].default == "127.0.0.1"

    def test_non_loopback_bind_warns(self, test_domain, caplog):
        with caplog.at_level(logging.WARNING, logger="protean.server.observatory"):
            _run([test_domain], host="0.0.0.0")

        messages = " ".join(r.getMessage() for r in caplog.records)
        assert "0.0.0.0" in messages
        assert "no authentication" in messages

    def test_loopback_bind_does_not_warn(self, test_domain, caplog):
        with caplog.at_level(logging.WARNING, logger="protean.server.observatory"):
            _run([test_domain], host="127.0.0.1")

        assert not any("no authentication" in r.getMessage() for r in caplog.records)

    @pytest.mark.parametrize(
        "host,is_loopback",
        [
            ("127.0.0.1", True),
            # Every address in 127.0.0.0/8 is loopback.
            ("127.0.1.1", True),
            ("::1", True),
            # The long form of the IPv6 loopback address.
            ("0:0:0:0:0:0:0:1", True),
            ("localhost", True),
            ("0.0.0.0", False),
            ("::", False),
            ("10.0.0.5", False),
            # The check never resolves a hostname, so only ``localhost`` counts as loopback.
            ("example.com", False),
        ],
    )
    def test_loopback_detection_is_semantic(self, host, is_loopback):
        assert Observatory._is_loopback_host(host) is is_loopback
