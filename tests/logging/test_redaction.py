import json
import logging
import time
from io import StringIO
from unittest.mock import patch

import pytest
import structlog

from protean.integrations.logging import (
    DEFAULT_REDACT_KEYS,
    ProteanRedactionFilter,
    make_redaction_processor,
    protean_redaction_processor,
)
from protean.utils.logging import configure_logging, get_logger, log_method_call


@pytest.fixture(autouse=True)
def _reset_logging():
    structlog.reset_defaults()
    root = logging.getLogger()
    saved_filters = list(root.filters)
    saved_handlers = list(root.handlers)
    saved_level = root.level
    root.filters = []
    root.handlers = []
    yield
    structlog.reset_defaults()
    root.filters = saved_filters
    root.handlers = saved_handlers
    root.setLevel(saved_level)


class TestRedactionProcessor:
    def test_top_level_password_redacted(self):
        proc = protean_redaction_processor
        event = {"event": "login", "password": "s3cret", "username": "alice"}
        out = proc(None, "info", event)
        assert out["password"] == "[REDACTED]"
        assert out["username"] == "alice"

    def test_nested_dict_redacted(self):
        proc = protean_redaction_processor
        event = {
            "event": "request",
            "payload": {
                "headers": {"authorization": "Bearer abc"},
                "body": {"x": 1},
            },
        }
        out = proc(None, "info", event)
        assert out["payload"]["headers"]["authorization"] == "[REDACTED]"
        assert out["payload"]["body"]["x"] == 1

    def test_list_of_dicts_redacted(self):
        proc = protean_redaction_processor
        event = {
            "event": "bulk",
            "users": [
                {"name": "a", "token": "t1"},
                {"name": "b", "token": "t2"},
            ],
        }
        out = proc(None, "info", event)
        assert out["users"][0]["token"] == "[REDACTED]"
        assert out["users"][1]["token"] == "[REDACTED]"
        assert out["users"][0]["name"] == "a"
        assert out["users"][1]["name"] == "b"

    def test_nested_input_is_not_changed_in_place(self):
        payload = {
            "headers": {"authorization": "Bearer abc"},
            "users": [{"token": "t1"}],
        }

        protean_redaction_processor(None, "info", {"event": "x", "payload": payload})

        assert payload == {
            "headers": {"authorization": "Bearer abc"},
            "users": [{"token": "t1"}],
        }

    def test_custom_redact_list_masks_custom_field(self):
        proc = make_redaction_processor(["x_custom_field"])
        event = {"event": "evt", "x_custom_field": "sensitive"}
        out = proc(None, "info", event)
        assert out["x_custom_field"] == "[REDACTED]"

    def test_custom_redact_list_unions_with_defaults(self):
        # A custom list cannot turn off masking of a core field such as ``password``.
        proc = make_redaction_processor(["only_this"])
        event = {"event": "evt", "password": "still_masked", "only_this": "gone"}
        out = proc(None, "info", event)
        assert out["only_this"] == "[REDACTED]"
        assert out["password"] == "[REDACTED]"

    def test_case_insensitive(self):
        proc = protean_redaction_processor
        event = {"event": "evt", "Password": "X", "TOKEN": "Y"}
        out = proc(None, "info", event)
        assert out["Password"] == "[REDACTED]"
        assert out["TOKEN"] == "[REDACTED]"

    def test_recursion_depth_bounded(self):
        deep: dict = {"token": "leaked"}
        for _ in range(100):
            deep = {"next": deep}
        event = {"event": "deep", "payload": deep}

        start = time.perf_counter()
        out = protean_redaction_processor(None, "info", event)
        elapsed = time.perf_counter() - start

        assert elapsed < 1.0
        # The test checks for no exception and no hang. The contents of ``out``
        # do not matter.
        assert "payload" in out

    def test_non_string_keys_ignored(self):
        proc = protean_redaction_processor
        event = {"event": "evt", 42: "not_a_string_key"}
        out = proc(None, "info", event)
        assert out[42] == "not_a_string_key"

    def test_default_keys_include_cookie_session_csrf(self):
        # An attacker can hijack a session with a cookie, session or CSRF value.
        assert "cookie" in DEFAULT_REDACT_KEYS
        assert "session" in DEFAULT_REDACT_KEYS
        assert "csrf" in DEFAULT_REDACT_KEYS

    def test_default_keys_mask_secret_and_api_key(self):
        out = protean_redaction_processor(
            None, "info", {"event": "evt", "secret": "s3cr3t", "api_key": "k-123"}
        )
        assert out["secret"] == "[REDACTED]"
        assert out["api_key"] == "[REDACTED]"


class TestRedactionFilter:
    def _build_record(self, **extra):
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="",
            lineno=0,
            msg="hello",
            args=(),
            exc_info=None,
        )
        for k, v in extra.items():
            setattr(record, k, v)
        return record

    def test_top_level_attribute_redacted(self):
        filt = ProteanRedactionFilter()
        record = self._build_record(password="secret", user="alice")
        assert filt.filter(record) is True
        assert record.password == "[REDACTED]"  # type: ignore[attr-defined]
        assert record.user == "alice"  # type: ignore[attr-defined]

    def test_nested_dict_attribute_redacted(self):
        filt = ProteanRedactionFilter()
        record = self._build_record(payload={"authorization": "Bearer x", "safe": "v"})
        filt.filter(record)
        assert record.payload["authorization"] == "[REDACTED]"  # type: ignore[attr-defined]
        assert record.payload["safe"] == "v"  # type: ignore[attr-defined]

    def test_custom_redact_list_unions_with_defaults(self):
        filt = ProteanRedactionFilter(redact=["my_secret_key"])
        record = self._build_record(my_secret_key="v", password="still_masked")
        filt.filter(record)
        assert record.my_secret_key == "[REDACTED]"  # type: ignore[attr-defined]
        # Defaults remain in effect alongside the configured custom keys.
        assert record.password == "[REDACTED]"  # type: ignore[attr-defined]

    def test_reserved_attrs_are_not_touched(self):
        filt = ProteanRedactionFilter()
        record = self._build_record(password="leaked")
        filt.filter(record)
        assert record.name == "test"
        assert record.levelname == "INFO"

    def test_dict_msg_with_args_keeps_its_placeholders(self):
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="",
            lineno=0,
            msg={"password": "%s"},
            args=("value",),
            exc_info=None,
        )
        ProteanRedactionFilter().filter(record)
        assert record.getMessage() == "{'password': 'value'}"

    def test_filter_never_suppresses_record(self):
        filt = ProteanRedactionFilter()
        record = self._build_record(password="x")
        assert filt.filter(record) is True


class TestConfigureLoggingWiresRedaction:
    def test_root_logger_has_redaction_filter(self):
        with patch.dict("os.environ", {}, clear=True):
            configure_logging(level="DEBUG", format="json", redact=["password"])

        root = logging.getLogger()
        assert any(isinstance(f, ProteanRedactionFilter) for f in root.filters)

    def test_redaction_filter_not_installed_when_redact_is_none(self):
        with patch.dict("os.environ", {}, clear=True):
            configure_logging(level="DEBUG", format="json")

        root = logging.getLogger()
        assert not any(isinstance(f, ProteanRedactionFilter) for f in root.filters)

    def test_dict_config_path_installs_redaction_filter(self):
        minimal_dict_config = {
            "version": 1,
            "disable_existing_loggers": False,
            "handlers": {
                "console": {
                    "class": "logging.StreamHandler",
                    "level": "INFO",
                }
            },
            "root": {"handlers": ["console"], "level": "INFO"},
        }
        with patch.dict("os.environ", {}, clear=True):
            configure_logging(dict_config=minimal_dict_config, redact=["password"])

        root = logging.getLogger()
        assert any(isinstance(f, ProteanRedactionFilter) for f in root.filters)

    @pytest.mark.parametrize("key", DEFAULT_REDACT_KEYS)
    def test_empty_redact_list_masks_the_default_keys(self, key, capsys):
        with patch.dict("os.environ", {}, clear=True):
            configure_logging(level="INFO", format="json", redact=[])

        get_logger("app").info("structlog login", **{key: "hunter2"})
        logging.getLogger("app").info("stdlib login", extra={key: "hunter2"})

        lines = [json.loads(line) for line in capsys.readouterr().err.splitlines()]
        assert [line[key] for line in lines] == ["[REDACTED]", "[REDACTED]"]

    def test_empty_redact_list_masks_the_default_keys_under_a_dict_config(self, capsys):
        dict_config = {
            "version": 1,
            "disable_existing_loggers": False,
            "formatters": {
                "json": {
                    "()": structlog.stdlib.ProcessorFormatter,
                    "processor": structlog.processors.JSONRenderer(),
                    "foreign_pre_chain": [structlog.stdlib.ExtraAdder()],
                }
            },
            "handlers": {
                "console": {"class": "logging.StreamHandler", "formatter": "json"}
            },
            "root": {"handlers": ["console"], "level": "INFO"},
        }
        with patch.dict("os.environ", {}, clear=True):
            configure_logging(dict_config=dict_config, redact=[])

        get_logger("app").info("structlog login", password="hunter2")
        logging.getLogger("app").info("stdlib login", extra={"password": "hunter2"})

        lines = [json.loads(line) for line in capsys.readouterr().err.splitlines()]
        assert [line["password"] for line in lines] == ["[REDACTED]", "[REDACTED]"]

    def test_empty_redact_list_masks_get_logger_events_on_a_named_handler(self, capsys):
        # Protean puts no redaction filter on a named logger's handler, so only the
        # structlog processor masks this event.
        dict_config = {
            "version": 1,
            "disable_existing_loggers": False,
            "handlers": {"own": {"class": "logging.StreamHandler"}},
            "loggers": {
                "app.named": {"handlers": ["own"], "level": "INFO", "propagate": False}
            },
        }
        with patch.dict("os.environ", {}, clear=True):
            configure_logging(dict_config=dict_config, redact=[])

        try:
            get_logger("app.named").info("login", password="hunter2")
        finally:
            named = logging.getLogger("app.named")
            named.handlers.clear()
            named.propagate = True
            named.setLevel(logging.NOTSET)

        err = capsys.readouterr().err
        assert "[REDACTED]" in err
        assert "hunter2" not in err

    def test_structlog_event_dict_is_redacted(self):
        buf = StringIO()

        with patch.dict("os.environ", {}, clear=True):
            configure_logging(level="DEBUG", format="json", redact=["password"])

        # Replacing the stream on the existing handler keeps the formatter that
        # configure_logging() installed.
        root = logging.getLogger()
        assert len(root.handlers) == 1, "configure_logging installed a single handler"
        root.handlers[0].stream = buf
        root.setLevel(logging.DEBUG)

        sl = get_logger("protean.test.redaction")
        sl.info("login_attempt", password="s3cret", username="alice")

        output = buf.getvalue()
        assert "[REDACTED]" in output
        assert "s3cret" not in output
        assert "alice" in output

    def test_log_method_call_redacts_kwargs(self):
        buf = StringIO()

        with patch.dict("os.environ", {}, clear=True):
            configure_logging(level="DEBUG", format="json", redact=["password"])

        root = logging.getLogger()
        assert len(root.handlers) == 1
        root.handlers[0].stream = buf
        root.setLevel(logging.DEBUG)

        @log_method_call
        def register(self_, username, password):
            return "ok"

        register(object(), username="alice", password="s3cret")

        output = buf.getvalue()
        assert "s3cret" not in output
        assert "[REDACTED]" in output


class TestRedactionContractInvariants:
    # If a change relaxes one of these invariants, sensitive values reach the logs.

    def test_default_redact_keys_always_present(self):
        # An operator's own ``[logging].redact`` list never removes a default key.
        # If ``_build_key_set`` replaced the defaults with that list, one custom
        # key would turn off masking of ``password`` and ``token``.
        from protean.integrations.logging import _build_key_set

        defaults = {k.lower() for k in DEFAULT_REDACT_KEYS}

        assert defaults <= _build_key_set(None)
        assert defaults <= _build_key_set([])
        assert defaults <= _build_key_set(["x_custom"])
        assert "x_custom" in _build_key_set(["x_custom"])
        assert defaults <= _build_key_set(["UPPER_KEY", "x"])
        assert "upper_key" in _build_key_set(["UPPER_KEY", "x"])

    def test_redaction_runs_after_caller_processors(self):
        # The redaction processor runs after the caller-supplied processors, so
        # it masks the fields they add. If it ran first, a custom processor could
        # pass ``password=...`` to the renderer unmasked.

        # The processor stands in for the correlation, OTel and business
        # processors that add fields to an event in the chain.
        def smuggler_processor(logger, method, event_dict):
            event_dict["password"] = "leaked_via_late_processor"
            return event_dict

        buf = StringIO()
        with patch.dict("os.environ", {}, clear=True):
            from protean.utils.logging import configure_logging as _cfg

            _cfg(
                level="DEBUG",
                format="json",
                redact=["password"],
                extra_processors=[smuggler_processor],
            )

        root = logging.getLogger()
        assert len(root.handlers) == 1
        root.handlers[0].stream = buf
        root.setLevel(logging.DEBUG)

        sl = get_logger("protean.test.redaction.contract")
        # The call site passes no ``password``.
        sl.info("event_without_password")

        output = buf.getvalue()
        assert "leaked_via_late_processor" not in output, (
            "Redaction processor must run AFTER caller-supplied processors — "
            "if it runs first, fields injected later bypass masking."
        )
        assert "[REDACTED]" in output
