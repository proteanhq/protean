import json
import logging
import os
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
class TestDomainTomlLoggingSection:
    def setup_method(self):
        structlog.reset_defaults()
        _clear_root_logger()

    def teardown_method(self):
        _clear_root_logger()

    def test_domain_toml_logging_section_applied(self):
        domain = Domain(
            root_path=str(Path(__file__).parent),
            name="TestLoggingConfig",
            config={
                "logging": {
                    "level": "DEBUG",
                    "per_logger": {
                        "protean.server.engine": "WARNING",
                    },
                }
            },
        )

        _clear_root_logger()

        with patch.dict(os.environ, {}, clear=True):
            domain.init(traverse=False)

        root = logging.getLogger()
        assert root.level == logging.DEBUG
        assert logging.getLogger("protean.server.engine").level == logging.WARNING

    def test_explicit_kwargs_override_config(self):
        domain = Domain(
            root_path=str(Path(__file__).parent),
            name="TestKwargsOverride",
            config={
                "logging": {
                    "level": "INFO",
                }
            },
        )

        _clear_root_logger()

        with patch.dict(os.environ, {}, clear=True):
            domain.configure_logging(level="DEBUG")

        root = logging.getLogger()
        assert root.level == logging.DEBUG

    def test_env_var_overrides_config_but_not_kwargs(self):
        domain = Domain(
            root_path=str(Path(__file__).parent),
            name="TestEnvPrecedence",
            config={
                "logging": {
                    "level": "INFO",
                }
            },
        )

        _clear_root_logger()

        with patch.dict(
            os.environ,
            {"PROTEAN_LOG_LEVEL": "WARNING"},
            clear=True,
        ):
            domain.configure_logging()

        root = logging.getLogger()
        assert root.level == logging.WARNING

        _clear_root_logger()

        with patch.dict(
            os.environ,
            {"PROTEAN_LOG_LEVEL": "WARNING"},
            clear=True,
        ):
            domain.configure_logging(level="DEBUG")

        assert root.level == logging.DEBUG

    def test_redact_list_passed_to_configure_logging(self):
        """The redact list from [logging] config is accessible in domain config."""
        domain = Domain(
            root_path=str(Path(__file__).parent),
            name="TestRedactConfig",
            config={
                "logging": {
                    "redact": ["custom_field"],
                }
            },
        )

        # This test checks only that the list reaches the domain config.
        assert domain.config["logging"]["redact"] == ["custom_field"]

    @pytest.mark.parametrize(
        "set_up_logging",
        [lambda d: d.init(traverse=False), lambda d: d.configure_logging()],
        ids=["init", "configure_logging"],
    )
    @pytest.mark.parametrize("redact", [[], False, ""])
    def test_empty_redact_setting_masks_the_default_keys(
        self, redact, set_up_logging, capsys
    ):
        domain = Domain(
            root_path=str(Path(__file__).parent),
            name="TestEmptyRedact",
            config={"logging": {"level": "INFO", "format": "json", "redact": redact}},
        )

        _clear_root_logger()

        with patch.dict(os.environ, {}, clear=True):
            set_up_logging(domain)
        capsys.readouterr()

        structlog.get_logger("app").info("structlog login", password="hunter2")
        logging.getLogger("app").info("stdlib login", extra={"password": "hunter2"})

        lines = [json.loads(line) for line in capsys.readouterr().err.splitlines()]
        assert [line["password"] for line in lines] == ["[REDACTED]", "[REDACTED]"]

    def test_redact_none_argument_turns_off_the_configured_redaction(self, capsys):
        domain = Domain(
            root_path=str(Path(__file__).parent),
            name="TestRedactNone",
            config={"logging": {"level": "INFO", "format": "json", "redact": []}},
        )

        _clear_root_logger()

        with patch.dict(os.environ, {}, clear=True):
            domain.configure_logging(redact=None)
            domain.init(traverse=False)
        capsys.readouterr()

        logging.getLogger("app").info("stdlib login", extra={"password": "hunter2"})

        [line] = capsys.readouterr().err.splitlines()
        assert json.loads(line)["password"] == "hunter2"

    def test_http_section_defaults_exposed(self):
        domain = Domain(
            root_path=str(Path(__file__).parent),
            name="TestHttpDefaults",
        )
        http_cfg = domain.config["logging"]["http"]
        assert http_cfg == {
            "enabled": True,
            "log_request_headers": False,
            "log_response_headers": False,
            "exclude_paths": [],
        }

    def test_http_section_overrides_merged(self):
        domain = Domain(
            root_path=str(Path(__file__).parent),
            name="TestHttpOverrides",
            config={
                "logging": {
                    "http": {
                        "enabled": False,
                        "exclude_paths": ["/healthz", "/readyz"],
                    }
                }
            },
        )
        http_cfg = domain.config["logging"]["http"]
        assert http_cfg["enabled"] is False
        assert http_cfg["exclude_paths"] == ["/healthz", "/readyz"]
        # Keys that the config leaves out keep their default values.
        assert http_cfg["log_request_headers"] is False
        assert http_cfg["log_response_headers"] is False

    def test_per_logger_map_from_config(self):
        domain = Domain(
            root_path=str(Path(__file__).parent),
            name="TestPerLogger",
            config={
                "logging": {
                    "per_logger": {
                        "myapp.orders": "DEBUG",
                        "myapp.payments": "ERROR",
                    },
                }
            },
        )

        _clear_root_logger()

        with patch.dict(os.environ, {}, clear=True):
            domain.configure_logging()

        assert logging.getLogger("myapp.orders").level == logging.DEBUG
        assert logging.getLogger("myapp.payments").level == logging.ERROR

    def test_format_config_applied(self):
        domain = Domain(
            root_path=str(Path(__file__).parent),
            name="TestFormatConfig",
            config={
                "logging": {
                    "format": "json",
                }
            },
        )

        _clear_root_logger()

        with patch.dict(os.environ, {}, clear=True):
            domain.configure_logging()

        root = logging.getLogger()
        assert len(root.handlers) > 0
        record = logging.LogRecord(
            "myapp", logging.WARNING, __file__, 0, "order placed", None, None
        )
        rendered = json.loads(root.handlers[0].format(record))
        assert rendered["event"] == "order placed"

    def test_empty_level_uses_env_default(self):
        domain = Domain(
            root_path=str(Path(__file__).parent),
            name="TestEmptyLevel",
            config={
                "logging": {
                    "level": "",
                }
            },
        )

        _clear_root_logger()

        with patch.dict(os.environ, {"PROTEAN_ENV": "production"}, clear=True):
            domain.configure_logging()

        root = logging.getLogger()
        # INFO is the default level for production.
        assert root.level == logging.INFO

    def test_repeated_configure_logging_no_duplicate_filters(self):
        from protean.integrations.logging import ProteanCorrelationFilter

        domain = Domain(
            root_path=str(Path(__file__).parent),
            name="TestNoDuplicateFilters",
        )

        _clear_root_logger()

        with patch.dict(os.environ, {}, clear=True):
            domain.configure_logging()
            domain.configure_logging()

        root = logging.getLogger()
        correlation_filters = [
            f for f in root.filters if isinstance(f, ProteanCorrelationFilter)
        ]
        assert len(correlation_filters) == 1
