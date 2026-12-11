import logging
import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
import structlog

from protean import Domain


def _clear_root_logger() -> None:
    root = logging.getLogger()
    root.handlers.clear()
    root.filters.clear()
    root.setLevel(logging.WARNING)


@pytest.mark.no_test_domain
class TestAutoConfigureLogging:
    def setup_method(self):
        structlog.reset_defaults()
        _clear_root_logger()

    def teardown_method(self):
        _clear_root_logger()

    def test_domain_init_auto_configures_logging(self):
        domain = Domain(
            root_path=str(Path(__file__).parent),
            name="TestAutoConfig",
        )

        # pytest may have added its LogCaptureHandler back since setup_method ran.
        _clear_root_logger()
        root = logging.getLogger()

        with patch.dict(os.environ, {}, clear=True):
            domain.init(traverse=False)

        assert len(root.handlers) > 0, "Auto-config should add handlers"
        # INFO is the default level when no environment variable is set.
        assert root.level == logging.INFO
        assert logging.getLogger("protean").getEffectiveLevel() == logging.INFO

    def test_domain_init_with_development_env_logs_at_debug(self):
        domain = Domain(
            root_path=str(Path(__file__).parent),
            name="TestAutoConfigDev",
        )

        _clear_root_logger()
        root = logging.getLogger()

        with patch.dict(os.environ, {"PROTEAN_ENV": "development"}, clear=True):
            domain.init(traverse=False)

        assert len(root.handlers) > 0, "Auto-config should add handlers"
        assert root.level == logging.DEBUG

    @pytest.mark.parametrize("env_value", ["1", "true", "True", "TRUE"])
    def test_protean_no_auto_logging_env_var(self, env_value: str):
        domain = Domain(
            root_path=str(Path(__file__).parent),
            name="TestNoAutoLogging",
        )

        _clear_root_logger()
        root = logging.getLogger()

        with patch.dict(os.environ, {"PROTEAN_NO_AUTO_LOGGING": env_value}, clear=True):
            domain.init(traverse=False)

        assert len(root.handlers) == 0

    def test_pre_existing_handlers_skip_auto_config(self):
        domain = Domain(
            root_path=str(Path(__file__).parent),
            name="TestPreExisting",
        )

        _clear_root_logger()
        root = logging.getLogger()

        existing_handler = logging.StreamHandler(sys.stderr)
        root.addHandler(existing_handler)
        handler_count_before = len(root.handlers)

        with patch.dict(os.environ, {}, clear=True):
            domain.init(traverse=False)

        assert existing_handler in root.handlers
        assert len(root.handlers) == handler_count_before

    def test_auto_config_failure_is_nonfatal(self):
        domain = Domain(
            root_path=str(Path(__file__).parent),
            name="TestNonfatalFailure",
        )

        _clear_root_logger()

        with (
            patch(
                "protean.domain.Domain.configure_logging",
                side_effect=RuntimeError("logging boom"),
            ),
            patch.dict(os.environ, {}, clear=True),
        ):
            domain.init(traverse=False)

    def test_auto_config_uses_domain_toml_logging_section(self):
        domain = Domain(
            root_path=str(Path(__file__).parent),
            name="TestAutoConfigToml",
            config={
                "logging": {
                    "level": "ERROR",
                }
            },
        )

        _clear_root_logger()
        root = logging.getLogger()

        with patch.dict(os.environ, {}, clear=True):
            domain.init(traverse=False)

        assert root.level == logging.ERROR
