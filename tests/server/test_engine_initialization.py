import asyncio
import logging
from unittest.mock import PropertyMock, patch

import pytest

from protean import Aggregate, Engine
from protean.domain import Domain
from protean.exceptions import ConfigurationError
from protean.port.broker import BrokerCapabilities
from protean.server.dlq_maintenance import DLQMaintenanceTask


def _register_aggregate(domain, provider="default"):
    """Store one aggregate in *provider*.

    The engine runs outbox processors only for providers an aggregate is
    stored in, so a domain needs one before it has any processor to inspect.
    """
    # Distinct names per provider, because the registry keys elements by name
    record_cls = type(
        f"{provider.capitalize()}Record",
        (Aggregate,),
        {"__annotations__": {"name": str | None}, "name": None},
        database=provider,
    )
    domain.register(record_cls)


def _domain_with_brokers(dlq_enabled, **providers):
    """Return an initialized domain with one broker for each name in *providers*."""
    domain = Domain(name="DLQConfig")
    configs = {
        "inline": {"provider": "inline"},
        # No server listens on port 1, so these tests cannot reach a running Redis.
        "redis_pubsub": {
            "provider": "redis_pubsub",
            "URI": "redis://127.0.0.1:1/0",
        },
    }
    domain.config["brokers"] = {
        name: configs[provider] for name, provider in providers.items()
    }
    domain.config["server"]["dlq"]["enabled"] = dlq_enabled
    domain.init(traverse=False)
    return domain


def test_engine_initialized_from_a_domain_object_owns_an_idle_loop(test_domain):
    engine = Engine(test_domain)
    assert engine.domain == test_domain
    assert engine.loop is not None
    assert isinstance(engine.loop, asyncio.SelectorEventLoop)
    assert engine.loop.is_running() is False
    assert engine.loop.is_closed() is False


class TestEngineObservatoryConfigFallback:
    _MISSING = object()

    @pytest.mark.no_test_domain
    @pytest.mark.parametrize(
        "observatory_config",
        [
            pytest.param(_MISSING, id="observatory-config-missing"),
            pytest.param(
                {"trace_retention_days": "not-a-number"}, id="retention-not-an-int"
            ),
            pytest.param({"trace_retention_days": float("inf")}, id="retention-inf"),
            pytest.param("not-a-table", id="observatory-config-not-a-table"),
        ],
    )
    def test_falls_back_to_seven_days(self, observatory_config):
        domain = Domain(name="Test")
        domain.init(traverse=False)
        if observatory_config is self._MISSING:
            domain.config.pop("observatory", None)
        else:
            domain.config["observatory"] = observatory_config

        with domain.domain_context():
            engine = Engine(domain, test_mode=True)
            assert engine.emitter._persist is True
            assert engine.emitter._retention_ms == 7 * 86_400_000


class TestEngineOutboxValidation:
    @pytest.mark.no_test_domain
    def test_engine_lets_a_dao_error_reach_the_caller(self):
        domain = Domain(name="Test")
        domain.config["server"]["default_subscription_type"] = "stream"
        domain.config["outbox"]["enabled"] = True
        domain.init(traverse=False)
        boom = RuntimeError("boom")

        with domain.domain_context():
            for outbox_repo in domain._outbox_repos.values():
                original_dao = type(outbox_repo)._dao
                type(outbox_repo)._dao = property(
                    lambda self: (_ for _ in ()).throw(boom)
                )

                try:
                    with pytest.raises(RuntimeError, match="boom") as exc:
                        Engine(domain, test_mode=True)
                finally:
                    type(outbox_repo)._dao = original_dao

                assert exc.value is boom

    @pytest.mark.no_test_domain
    def test_engine_raises_when_the_store_has_no_outbox_table(self):
        domain = Domain(name="Test")
        domain.config["server"]["default_subscription_type"] = "stream"
        domain.config["outbox"]["enabled"] = True
        domain.init(traverse=False)

        with domain.domain_context():
            outbox_repos = list(domain._outbox_repos.values())
            assert outbox_repos
            dao_cls = type(outbox_repos[0]._dao)
            with patch.object(dao_cls, "has_table", return_value=False):
                with pytest.raises(
                    ConfigurationError,
                    match=(
                        r"Outbox table not found for provider 'default'\. "
                        r"Run 'protean db setup' to create it, or "
                        r"'protean db migrate' and 'protean db upgrade'"
                    ),
                ) as exc:
                    Engine(domain, test_mode=True)

                assert "setup-outbox" not in str(exc.value)

    @pytest.mark.no_test_domain
    def test_engine_lets_a_table_probe_error_reach_the_caller(self):
        domain = Domain(name="Test")
        domain.config["server"]["default_subscription_type"] = "stream"
        domain.config["outbox"]["enabled"] = True
        domain.init(traverse=False)
        boom = RuntimeError("boom")

        with domain.domain_context():
            outbox_repos = list(domain._outbox_repos.values())
            assert outbox_repos
            dao_cls = type(outbox_repos[0]._dao)
            with patch.object(dao_cls, "has_table", side_effect=boom):
                with pytest.raises(RuntimeError) as exc:
                    Engine(domain, test_mode=True)

            assert exc.value is boom

    @pytest.mark.no_test_domain
    def test_engine_reraises_a_capability_flag_mismatch_as_it_is(self):
        domain = Domain(name="Test")
        domain.config["server"]["default_subscription_type"] = "stream"
        domain.config["outbox"]["enabled"] = True
        domain.init(traverse=False)
        mismatch = ConfigurationError(
            "Provider `default` declares `NATIVE_CLAIM`, but DAO class "
            "`DictDAO` does not subclass `NativeClaimPort`"
        )

        with domain.domain_context():
            for outbox_repo in domain._outbox_repos.values():
                original_dao = type(outbox_repo)._dao
                type(outbox_repo)._dao = property(
                    lambda self: (_ for _ in ()).throw(mismatch)
                )

                try:
                    with pytest.raises(ConfigurationError) as exc:
                        Engine(domain, test_mode=True)
                finally:
                    type(outbox_repo)._dao = original_dao

                assert exc.value is mismatch


class TestEngineOutboxSkipsUnmanagedProviders:
    @pytest.mark.no_test_domain
    def test_no_outbox_processor_for_unmanaged_provider(self):
        domain = Domain(name="Test")
        domain.config["server"]["default_subscription_type"] = "stream"
        domain.config["outbox"]["enabled"] = True
        domain.config["databases"]["unmanaged"] = {
            "provider": "memory",
            "managed": False,
        }
        _register_aggregate(domain)
        _register_aggregate(domain, provider="unmanaged")
        domain.init(traverse=False)

        with domain.domain_context():
            domain.setup_database()
            engine = Engine(domain, test_mode=True)

            assert set(engine._outbox_processors) == {
                "outbox-processor-default-to-default"
            }

    @pytest.mark.no_test_domain
    def test_outbox_processor_created_for_managed_provider(self):
        domain = Domain(name="Test")
        domain.config["server"]["default_subscription_type"] = "stream"
        domain.config["outbox"]["enabled"] = True
        domain.config["databases"]["secondary"] = {
            "provider": "memory",
            "managed": True,
        }
        _register_aggregate(domain)
        _register_aggregate(domain, provider="secondary")
        domain.init(traverse=False)

        with domain.domain_context():
            domain.setup_database()
            engine = Engine(domain, test_mode=True)

            assert set(engine._outbox_processors) == {
                "outbox-processor-default-to-default",
                "outbox-processor-secondary-to-default",
            }

    @pytest.mark.no_test_domain
    def test_external_outbox_processor_skips_unmanaged(self):
        domain = Domain(name="Test")
        domain.config["server"]["default_subscription_type"] = "stream"
        domain.config["outbox"]["enabled"] = True
        domain.config["databases"]["unmanaged"] = {
            "provider": "memory",
            "managed": False,
        }
        domain.config["brokers"]["external_broker"] = {
            "provider": "inline",
        }
        domain.config["outbox"]["external_brokers"] = ["external_broker"]
        _register_aggregate(domain)
        _register_aggregate(domain, provider="unmanaged")
        domain.init(traverse=False)

        with domain.domain_context():
            domain.setup_database()
            engine = Engine(domain, test_mode=True)

            assert set(engine._outbox_processors) == {
                "outbox-processor-default-to-default",
                "outbox-processor-default-to-external_broker-external",
            }


class TestEngineInitializationFailure:
    def test_loop_is_closed_when_wiring_raises(self, test_domain):
        # An outbox that names an unconfigured external broker fails wiring
        test_domain.config["outbox"]["enabled"] = True
        test_domain.config["outbox"]["external_brokers"] = ["missing"]

        loops = []
        real_new_event_loop = asyncio.new_event_loop

        def _tracked_new_event_loop():
            loop = real_new_event_loop()
            loops.append(loop)
            return loop

        # __init__ opens the loop before it wires anything, and the caller never
        # gets a reference to a half-built engine, so a failure past that point
        # would leak the loop unless __init__ closes it itself.
        with (
            patch(
                "protean.server.engine.asyncio.new_event_loop",
                side_effect=_tracked_new_event_loop,
            ),
            pytest.raises(ValueError, match="External broker 'missing'"),
        ):
            Engine(test_domain, test_mode=True)

        assert len(loops) == 1
        assert loops[0].is_closed() is True


def _init_skipped_records(caplog):
    return [
        r for r in caplog.records if r.message == "engine.dlq_maintenance_init_skipped"
    ]


_WHOLE_NUMBER_KEYS = ["retention_hours", "alert_threshold", "check_interval_seconds"]


class TestEngineDlqMaintenanceConfig:
    @pytest.fixture
    def broker_config(self):
        # The engine raises before it builds the task on a broker without
        # dead-letter queues, so these tests do not follow ``--broker``.
        return {"provider": "inline"}

    @staticmethod
    def _engine(domain, **dlq):
        domain.config["server"]["dlq"] = {"enabled": True, **dlq}
        return Engine(domain, test_mode=True)

    @pytest.mark.parametrize("key", _WHOLE_NUMBER_KEYS)
    def test_text_that_is_not_a_number_raises(self, test_domain, key):
        with pytest.raises(ConfigurationError) as exc:
            self._engine(test_domain, **{key: "7d"})

        assert (
            str(exc.value)
            == f"server.dlq.{key} must be a positive whole number, got '7d'"
        )

    @pytest.mark.parametrize("key", _WHOLE_NUMBER_KEYS)
    @pytest.mark.parametrize(
        "value",
        [
            0,
            -5,
            1.5,
            0.0,
            True,
            False,
            None,
            "",
            "0",
            "-5",
            "1.5",
            float("inf"),
            float("nan"),
            [24],
        ],
        ids=repr,
    )
    def test_value_that_is_not_a_positive_whole_number_raises(
        self, test_domain, key, value
    ):
        with pytest.raises(ConfigurationError) as exc:
            self._engine(test_domain, **{key: value})

        assert (
            str(exc.value)
            == f"server.dlq.{key} must be a positive whole number, got {value!r}"
        )

    @pytest.mark.parametrize("value", [5, 0, False, ["myapp.alerts.notify"]], ids=repr)
    def test_alert_callback_that_is_not_a_string_raises(self, test_domain, value):
        with pytest.raises(ConfigurationError) as exc:
            self._engine(test_domain, alert_callback=value)

        assert (
            str(exc.value) == "server.dlq.alert_callback must be a dotted import path, "
            f"got {value!r}"
        )

    @pytest.mark.parametrize("value", ["on", "", True, False, None], ids=repr)
    def test_dlq_config_that_is_not_a_table_raises(self, test_domain, value):
        test_domain.config["server"]["dlq"] = value

        with pytest.raises(ConfigurationError) as exc:
            Engine(test_domain, test_mode=True)

        assert str(exc.value) == f"[server.dlq] must be a table, got {value!r}"

    def test_disabled_task_leaves_its_values_unchecked(self, test_domain, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.server.engine"):
            engine = self._engine(
                test_domain, enabled=False, retention_hours="7d", alert_callback=5
            )

        assert engine._dlq_maintenance is None
        assert _init_skipped_records(caplog) == []

    @pytest.mark.parametrize(
        "value", [True, "true", "1", "yes", "on", " TRUE ", "true\n"], ids=repr
    )
    def test_true_value_of_enabled_builds_the_task(self, test_domain, value):
        engine = self._engine(test_domain, enabled=value)

        assert isinstance(engine._dlq_maintenance, DLQMaintenanceTask)

    @pytest.mark.parametrize(
        "value",
        [False, "false", "0", "no", "off", "", "  ", " Off ", "\toff\n"],
        ids=repr,
    )
    def test_false_value_of_enabled_builds_no_task(self, test_domain, value):
        # The invalid retention would raise if the engine read ``value`` as true.
        engine = self._engine(test_domain, enabled=value, retention_hours="7d")

        assert engine._dlq_maintenance is None

    def test_section_with_no_enabled_key_builds_no_task(self, test_domain):
        test_domain.config["server"]["dlq"] = {"retention_hours": 24}

        engine = Engine(test_domain, test_mode=True)

        assert engine._dlq_maintenance is None

    @pytest.mark.parametrize(
        "value",
        [
            0,
            1,
            2,
            0.0,
            1.0,
            None,
            [],
            ["true"],
            {},
            {"on": True},
            "maybe",
            " Maybe ",
            "tru",
            "enabled",
            "y",
            "10",
        ],
        ids=repr,
    )
    def test_enabled_that_is_not_a_boolean_or_a_spelling_raises(
        self, test_domain, value
    ):
        with pytest.raises(ConfigurationError) as exc:
            self._engine(test_domain, enabled=value)

        assert str(exc.value) == (
            f"server.dlq.enabled must be a boolean, got {value!r}. "
            "Accepted string spellings: '1', 'on', 'true', 'yes', "
            "'0', 'false', 'no', 'off', "
            "and the empty string, which reads as false."
        )

    @pytest.mark.parametrize(
        ("module", "error"),
        [
            ("raises_runtime_error", RuntimeError),
            ("raises_configuration_error", ConfigurationError),
            ("raises_value_error", ValueError),
        ],
    )
    def test_callback_module_that_raises_on_import_logs_an_error(
        self, test_domain, caplog, module, error
    ):
        path = f"tests.server.dlq_callbacks.{module}.notify"

        with caplog.at_level(logging.DEBUG, logger="protean.server.engine"):
            engine = self._engine(test_domain, alert_callback=path)

        assert engine._dlq_maintenance is None
        [record] = _init_skipped_records(caplog)
        assert record.levelno == logging.ERROR
        assert record.exc_info[0] is error
        assert "no pager token" in str(record.exc_info[1])

    @pytest.mark.parametrize(
        ("key", "attribute"),
        [
            ("retention_hours", "retention_hours"),
            ("alert_threshold", "alert_threshold"),
            ("check_interval_seconds", "check_interval"),
        ],
    )
    @pytest.mark.parametrize("value", ["24", 24, 24.0], ids=repr)
    def test_whole_number_sets_the_value(self, test_domain, key, attribute, value):
        engine = self._engine(test_domain, **{key: value})

        checked = getattr(engine._dlq_maintenance, attribute)
        assert checked == 24
        assert isinstance(checked, int)

    @pytest.mark.parametrize(
        ("dlq", "message"),
        [
            ("on", "[server.dlq] must be a table, got 'on'"),
            (
                {"retention_hours": "7d"},
                "server.dlq.retention_hours must be a positive whole number, got '7d'",
            ),
        ],
        ids=["section", "value"],
    )
    def test_building_the_task_directly_checks_the_config(
        self, test_domain, dlq, message
    ):
        engine = self._engine(test_domain, enabled=False)
        test_domain.config["server"]["dlq"] = dlq

        with pytest.raises(ConfigurationError) as exc:
            DLQMaintenanceTask(engine)

        assert str(exc.value) == message

    def test_missing_keys_take_the_defaults(self, test_domain):
        task = self._engine(test_domain)._dlq_maintenance

        assert task.retention_hours == 168
        assert task.alert_threshold == 100
        assert task.check_interval == 60
        assert task.alert_callback is None

    @pytest.mark.no_test_domain
    def test_environment_variable_sets_the_retention(self, tmp_path, monkeypatch):
        monkeypatch.setenv("DLQ_HOURS", "24")
        (tmp_path / "domain.toml").write_text(
            '[server.dlq]\nenabled = true\nretention_hours = "${DLQ_HOURS}"\n',
            encoding="utf-8",
        )
        domain = Domain(root_path=str(tmp_path), name="DlqFromEnv")
        domain.init(traverse=False)
        try:
            with domain.domain_context():
                assert domain.config["server"]["dlq"]["retention_hours"] == "24"
                engine = Engine(domain, test_mode=True)
                assert engine._dlq_maintenance.retention_hours == 24
        finally:
            domain.close()

    @pytest.mark.no_test_domain
    @pytest.mark.parametrize(
        ("text", "builds_task"), [("true", True), ("false", False)]
    )
    def test_environment_variable_sets_enabled(
        self, tmp_path, monkeypatch, text, builds_task
    ):
        monkeypatch.setenv("DLQ_ON", text)
        (tmp_path / "domain.toml").write_text(
            '[server.dlq]\nenabled = "${DLQ_ON}"\n', encoding="utf-8"
        )
        domain = Domain(root_path=str(tmp_path), name="DlqFromEnv")
        domain.init(traverse=False)
        try:
            with domain.domain_context():
                assert domain.config["server"]["dlq"]["enabled"] == text
                engine = Engine(domain, test_mode=True)
                assert (engine._dlq_maintenance is not None) is builds_task
        finally:
            domain.close()

    def test_callback_that_cannot_be_imported_leaves_the_task_running(
        self, test_domain, caplog
    ):
        with caplog.at_level(logging.DEBUG, logger="protean.server"):
            engine = self._engine(test_domain, alert_callback="nope.nope")

        assert engine._dlq_maintenance is not None
        assert engine._dlq_maintenance.alert_callback is None
        [record] = [
            r for r in caplog.records if r.message == "dlq.callback_import_failed"
        ]
        assert record.levelno == logging.WARNING
        assert _init_skipped_records(caplog) == []

    @pytest.fixture
    def broker_without_dlq_support(self, test_domain, monkeypatch):
        monkeypatch.setattr(
            type(test_domain.brokers["default"]),
            "capabilities",
            property(lambda self: BrokerCapabilities.BASIC_PUBSUB),
        )

    @pytest.mark.usefixtures("broker_without_dlq_support")
    def test_invalid_value_raises_when_no_broker_supports_a_dlq(self, test_domain):
        with pytest.raises(ConfigurationError) as exc:
            self._engine(test_domain, retention_hours="7d")

        assert (
            str(exc.value)
            == "server.dlq.retention_hours must be a positive whole number, got '7d'"
        )

    @pytest.mark.no_test_domain
    @pytest.mark.parametrize(
        ("providers", "listed"),
        [
            ({"default": "redis_pubsub"}, "Configured brokers: 'default'."),
            (
                {"default": "redis_pubsub", "alerts": "redis_pubsub"},
                "Configured brokers: 'default', 'alerts'.",
            ),
        ],
    )
    def test_engine_raises_when_dlq_is_enabled_and_no_broker_supports_it(
        self, providers, listed
    ):
        domain = _domain_with_brokers(True, **providers)

        with domain.domain_context(), pytest.raises(ConfigurationError) as exc:
            Engine(domain, test_mode=True)

        message = str(exc.value)
        assert "[server.dlq] is enabled" in message
        assert "no configured broker supports dead-letter queues" in message
        assert listed in message
        assert "Set 'enabled = false' under [server.dlq]" in message
        assert "such as 'inline' or 'redis'" in message
        assert "The value of 'enabled'" not in message

    @pytest.mark.no_test_domain
    def test_the_error_shows_an_enabled_value_that_is_a_string(self):
        domain = _domain_with_brokers(" ON ", default="redis_pubsub")

        with domain.domain_context(), pytest.raises(ConfigurationError) as exc:
            Engine(domain, test_mode=True)

        message = str(exc.value)
        assert "[server.dlq] is enabled" in message
        assert "The value of 'enabled' is ' ON ', which reads as true." in message

    @pytest.mark.no_test_domain
    @pytest.mark.parametrize("value", [0, 1, None, "maybe"], ids=repr)
    def test_invalid_enabled_raises_when_no_broker_supports_a_dlq(self, value):
        domain = _domain_with_brokers(value, default="redis_pubsub")

        with domain.domain_context(), pytest.raises(ConfigurationError) as exc:
            Engine(domain, test_mode=True)

        message = str(exc.value)
        assert f"server.dlq.enabled must be a boolean, got {value!r}." in message
        assert "no configured broker" not in message

    @pytest.mark.no_test_domain
    @pytest.mark.parametrize(
        ("value", "expected"),
        [("true", "Call `domain.init()`"), (1, "server.dlq.enabled must be a boolean")],
        ids=["true spelling", "invalid"],
    )
    def test_enabled_is_checked_before_the_domain_is_initialized(self, value, expected):
        domain = Domain(name="DLQConfig")
        domain.config["server"]["dlq"]["enabled"] = value

        with domain.domain_context(), pytest.raises(ConfigurationError) as exc:
            Engine(domain, test_mode=True)

        assert expected in str(exc.value)

    @pytest.mark.no_test_domain
    def test_false_spelling_needs_no_initialized_domain(self):
        domain = Domain(name="DLQConfig")
        domain.config["server"]["dlq"]["enabled"] = "false"

        with domain.domain_context():
            engine = Engine(domain, test_mode=True)

        assert engine._dlq_maintenance is None

    @pytest.mark.no_test_domain
    def test_engine_asks_for_init_when_dlq_is_enabled_on_an_uninitialized_domain(self):
        domain = Domain(name="DLQConfig")
        domain.config["server"]["dlq"]["enabled"] = True

        with (
            domain.domain_context(),
            pytest.raises(ConfigurationError, match=r"Call `domain\.init\(\)`"),
        ):
            Engine(domain, test_mode=True)

    @pytest.mark.no_test_domain
    def test_an_error_from_the_broker_capabilities_reaches_the_caller(self):
        domain = _domain_with_brokers(True, default="inline")

        with (
            domain.domain_context(),
            patch.object(
                type(domain.brokers["default"]),
                "capabilities",
                new_callable=PropertyMock,
                side_effect=RuntimeError("capabilities unavailable"),
            ),
            pytest.raises(RuntimeError, match="capabilities unavailable"),
        ):
            Engine(domain, test_mode=True)

    @pytest.mark.no_test_domain
    @pytest.mark.parametrize(
        "providers",
        [
            {"default": "inline", "alerts": "redis_pubsub"},
            {"default": "redis_pubsub", "alerts": "inline"},
        ],
    )
    def test_engine_builds_dlq_upkeep_when_any_broker_supports_it(self, providers):
        domain = _domain_with_brokers(True, **providers)

        with domain.domain_context():
            engine = Engine(domain, test_mode=True)

        assert isinstance(engine._dlq_maintenance, DLQMaintenanceTask)

    @pytest.mark.no_test_domain
    @pytest.mark.parametrize("value", [False, "false", "0", ""], ids=repr)
    def test_engine_starts_when_dlq_is_disabled_and_no_broker_supports_it(self, value):
        domain = _domain_with_brokers(value, default="redis_pubsub")

        with domain.domain_context():
            engine = Engine(domain, test_mode=True)

        assert engine._dlq_maintenance is None
