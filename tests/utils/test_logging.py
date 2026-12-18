import logging
import os
from unittest.mock import patch

import pytest
import structlog

from protean.utils.logging import (
    add_context,
    clear_context,
    configure_for_testing,
    configure_logging,
    get_logger,
    log_method_call,
)


class TestConfigureLogging:
    def setup_method(self):
        structlog.reset_defaults()
        root = logging.getLogger()
        root.handlers = []
        root.setLevel(logging.WARNING)

    def test_unset_env_defaults_to_info_with_console_renderer(self):
        with patch.dict(os.environ, {}, clear=True):
            configure_logging()

        root = logging.getLogger()
        assert root.level == logging.INFO
        assert logging.getLogger("protean").getEffectiveLevel() == logging.INFO
        assert len(root.handlers) == 1
        handler = root.handlers[0]
        assert isinstance(handler, logging.StreamHandler)
        assert isinstance(handler.formatter, structlog.stdlib.ProcessorFormatter)
        assert isinstance(
            handler.formatter.processors[-1], structlog.dev.ConsoleRenderer
        )

    @pytest.mark.parametrize("var", ["PROTEAN_ENV", "ENV", "ENVIRONMENT"])
    def test_explicit_development_env_sets_debug_level(self, var):
        with patch.dict(os.environ, {var: "development"}, clear=True):
            configure_logging()

        assert logging.getLogger().level == logging.DEBUG
        assert logging.getLogger("protean").getEffectiveLevel() == logging.DEBUG

    @pytest.mark.parametrize(
        "env",
        [
            {"PROTEAN_ENV": "Development"},
            {"PROTEAN_ENV": "", "ENV": "development"},
        ],
        ids=["mixed_case", "empty_protean_env_falls_through"],
    )
    def test_development_env_variants_set_debug_level(self, env):
        with patch.dict(os.environ, env, clear=True):
            configure_logging()

        assert logging.getLogger().level == logging.DEBUG

    @pytest.mark.parametrize("value", ["dev", "local"])
    def test_unmapped_env_value_defaults_to_info_with_console_renderer(self, value):
        with patch.dict(os.environ, {"PROTEAN_ENV": value}, clear=True):
            configure_logging()

        root = logging.getLogger()
        assert root.level == logging.INFO
        assert isinstance(
            root.handlers[0].formatter.processors[-1], structlog.dev.ConsoleRenderer
        )

    def test_log_level_env_var_raises_unset_env_to_debug(self):
        with patch.dict(os.environ, {"PROTEAN_LOG_LEVEL": "DEBUG"}, clear=True):
            configure_logging()

        assert logging.getLogger().level == logging.DEBUG

    @pytest.mark.no_test_domain
    def test_asks_structlog_to_cache_loggers(self, monkeypatch):
        """Each structlog logger is cached after its first use.

        The suite turns the cache off in `tests/conftest.py`, so this test
        restores the real `structlog.configure`.
        """
        monkeypatch.setattr(structlog, "configure", structlog.configure.__wrapped__)
        configure_logging(level="INFO")

        assert structlog.get_config()["cache_logger_on_first_use"] is True

    def test_production_env_sets_info_level(self):
        with patch.dict(os.environ, {"PROTEAN_ENV": "production"}, clear=True):
            configure_logging()

        root = logging.getLogger()
        assert root.level == logging.INFO

    def test_test_env_sets_warning_level(self):
        with patch.dict(os.environ, {"PROTEAN_ENV": "test"}, clear=True):
            configure_logging()

        root = logging.getLogger()
        assert root.level == logging.WARNING

    def test_explicit_level_overrides_env(self):
        with patch.dict(os.environ, {"PROTEAN_ENV": "production"}, clear=True):
            configure_logging(level="DEBUG")

        root = logging.getLogger()
        assert root.level == logging.DEBUG

    def test_log_level_env_var_overrides_env_default(self):
        with patch.dict(
            os.environ,
            {"PROTEAN_ENV": "production", "PROTEAN_LOG_LEVEL": "DEBUG"},
            clear=True,
        ):
            configure_logging()

        root = logging.getLogger()
        assert root.level == logging.DEBUG

    def test_file_handlers_disabled_by_default(self):
        with patch.dict(os.environ, {}, clear=True):
            configure_logging()

        root = logging.getLogger()
        file_handlers = [h for h in root.handlers if isinstance(h, logging.FileHandler)]
        assert len(file_handlers) == 0

    def test_file_handlers_created_with_log_dir(self, tmp_path):
        with patch.dict(os.environ, {}, clear=True):
            configure_logging(log_dir=tmp_path, log_file_prefix="testapp")

        root = logging.getLogger()
        file_handlers = [h for h in root.handlers if isinstance(h, logging.FileHandler)]
        assert len(file_handlers) == 2
        filenames = {h.baseFilename for h in file_handlers}
        assert str(tmp_path / "testapp.log") in filenames
        assert str(tmp_path / "testapp_error.log") in filenames

    def test_noisy_loggers_suppressed(self):
        with patch.dict(os.environ, {}, clear=True):
            configure_logging()

        assert logging.getLogger("urllib3").level == logging.WARNING
        assert logging.getLogger("sqlalchemy.engine").level == logging.WARNING
        assert logging.getLogger("redis").level == logging.WARNING

    def test_framework_loggers_set_at_non_debug(self):
        with patch.dict(os.environ, {"PROTEAN_ENV": "production"}, clear=True):
            configure_logging()

        assert logging.getLogger("protean.server.engine").level == logging.INFO
        assert logging.getLogger("protean.core").level == logging.WARNING

    def test_framework_loggers_debug_when_debug(self):
        with patch.dict(os.environ, {}, clear=True):
            configure_logging(level="DEBUG")

        assert logging.getLogger("protean").level == logging.DEBUG

    def test_reconfiguring_from_debug_to_unset_env_returns_to_info(self):
        with patch.dict(os.environ, {}, clear=True):
            configure_logging(level="DEBUG")
            configure_logging()

        assert logging.getLogger("protean").getEffectiveLevel() == logging.INFO

    def test_reconfiguring_from_info_to_debug_clears_framework_levels(self):
        with patch.dict(os.environ, {}, clear=True):
            configure_logging()
            configure_logging(level="DEBUG")

        assert logging.getLogger("protean.core").getEffectiveLevel() == logging.DEBUG

    def test_reconfiguration_removes_old_handlers(self, tmp_path):
        with patch.dict(os.environ, {}, clear=True):
            configure_logging(log_dir=tmp_path)
            configure_logging(log_dir=tmp_path)

        root = logging.getLogger()
        # One console handler and two file handlers.
        assert len(root.handlers) == 3


class TestGetLogger:
    def test_returns_structlog_logger(self):
        configure_logging()
        logger = get_logger("test.module")
        # `structlog.get_logger` returns a `BoundLoggerLazyProxy` around the
        # configured `BoundLogger`, so the test checks for the logging methods.
        assert hasattr(logger, "info")
        assert hasattr(logger, "debug")
        assert hasattr(logger, "warning")
        assert hasattr(logger, "error")
        assert hasattr(logger, "bind")


class TestContextManagement:
    def setup_method(self):
        clear_context()

    def teardown_method(self):
        clear_context()

    def test_add_and_clear_context_roundtrip(self):
        add_context(request_id="abc-123")
        ctx = structlog.contextvars.get_contextvars()
        assert ctx.get("request_id") == "abc-123"

        clear_context()
        ctx = structlog.contextvars.get_contextvars()
        assert "request_id" not in ctx

    def test_multiple_context_values(self):
        add_context(request_id="abc-123")
        add_context(user_id="user-456")
        ctx = structlog.contextvars.get_contextvars()
        assert ctx.get("request_id") == "abc-123"
        assert ctx.get("user_id") == "user-456"


class TestLogMethodCall:
    def test_decorated_function_returns_value(self):
        @log_method_call
        def add(a, b):
            return a + b

        configure_logging(level="DEBUG")
        assert add(1, 2) == 3

    def test_decorated_function_raises_exception(self):
        @log_method_call
        def fail():
            raise ValueError("boom")

        configure_logging(level="DEBUG")
        with pytest.raises(ValueError, match="boom"):
            fail()

    def test_preserves_function_metadata(self):
        @log_method_call
        def my_function():
            pass

        assert my_function.__name__ == "my_function"


class TestConfigureForTesting:
    def test_sets_warning_level(self):
        configure_logging(level="DEBUG")
        configure_for_testing()
        assert logging.getLogger().level == logging.WARNING

    def test_removes_file_handlers(self, tmp_path):
        configure_logging(log_dir=tmp_path)
        root = logging.getLogger()
        assert any(isinstance(h, logging.FileHandler) for h in root.handlers)

        configure_for_testing()
        assert not any(isinstance(h, logging.FileHandler) for h in root.handlers)
        assert any(isinstance(h, logging.StreamHandler) for h in root.handlers)


class TestPerLoggerMap:
    def setup_method(self):
        structlog.reset_defaults()
        root = logging.getLogger()
        root.handlers = []
        root.setLevel(logging.WARNING)

    def test_per_logger_map_applied(self):
        with patch.dict(os.environ, {}, clear=True):
            configure_logging(
                per_logger={
                    "foo.bar": "DEBUG",
                    "baz.qux": "ERROR",
                }
            )

        assert logging.getLogger("foo.bar").level == logging.DEBUG
        assert logging.getLogger("baz.qux").level == logging.ERROR

    def test_per_logger_case_insensitive(self):
        with patch.dict(os.environ, {}, clear=True):
            configure_logging(per_logger={"test.logger": "warning"})

        assert logging.getLogger("test.logger").level == logging.WARNING

    def test_per_logger_none_is_noop(self):
        with patch.dict(os.environ, {}, clear=True):
            configure_logging(per_logger=None)
        # The test passes when the call raises nothing.


class TestFormatSelection:
    def test_json_format_forced_in_development(self):
        with patch.dict(os.environ, {"PROTEAN_ENV": "development"}, clear=True):
            configure_logging(format="json")

        handler = logging.getLogger().handlers[0]
        assert isinstance(
            handler.formatter.processors[-1], structlog.processors.JSONRenderer
        )
        assert (
            structlog.get_config()["processors"][-1]
            is structlog.stdlib.ProcessorFormatter.wrap_for_formatter
        )

    def test_console_format_forced_in_production(self):
        with patch.dict(os.environ, {"PROTEAN_ENV": "production"}, clear=True):
            configure_logging(format="console")

        handler = logging.getLogger().handlers[0]
        assert isinstance(
            handler.formatter.processors[-1], structlog.dev.ConsoleRenderer
        )
        assert (
            structlog.get_config()["processors"][-1]
            is structlog.stdlib.ProcessorFormatter.wrap_for_formatter
        )
