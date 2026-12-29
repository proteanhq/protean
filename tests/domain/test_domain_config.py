import pytest

from protean import Aggregate
from protean.domain import Domain
from protean.domain.config import Config2, _default_config
from protean.exceptions import ConfigurationError
from protean.fields import auto
from protean.server.outbox_processor import OutboxProcessor
from protean.server.subscription.stream_subscription import StreamSubscription


class AutoTest(Aggregate):
    auto_field: str = auto(identifier=True, max_length=255)


def test_invalid_identity_strategy():
    domain = Domain()
    try:
        domain.config["identity_strategy"] = "invalid"

        domain.register(AutoTest)
        domain.init(traverse=False)
        with domain.domain_context():
            with pytest.raises(ConfigurationError) as exc:
                AutoTest()

            assert "Unknown Identity Strategy" in str(exc.value)
    finally:
        domain.close()


def test_error_on_no_identity_function_if_strategy_is_function():
    domain = Domain()
    try:
        domain.config["identity_strategy"] = "function"

        domain.register(AutoTest)
        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        assert "no Identity Function is provided" in exc.value.args[0]["element"]
    finally:
        domain.close()


class TestPriorityLanesDefaults:
    # The defaults match the runtime .get() fallbacks in outbox_processor.py,
    # stream_subscription.py and dlq.py, so the explicit default changes no
    # behaviour.

    def test_default_config_has_priority_lanes(self):
        config = _default_config()
        assert config["server"]["priority_lanes"] == {
            "enabled": False,
            "threshold": 0,
            "backfill_suffix": "backfill",
        }

    def test_partial_override_merges_with_defaults(self):
        # _deep_merge keeps the unset keys and does not replace the whole sub-dict.
        config = Config2.load_from_dict(
            {"server": {"priority_lanes": {"enabled": True}}}
        )

        assert config["server"]["priority_lanes"] == {
            "enabled": True,
            "threshold": 0,
            "backfill_suffix": "backfill",
        }

    @pytest.mark.no_test_domain
    def test_domain_with_no_priority_lanes_override_initializes(self):
        # The default passes _validate_priority_lanes_config in a domain that does
        # not set priority_lanes.
        domain = Domain(__name__, "TestNoPriorityLanesOverride")
        try:
            domain.register(AutoTest)
            domain.init(traverse=False)

            assert domain.config["server"]["priority_lanes"] == {
                "enabled": False,
                "threshold": 0,
                "backfill_suffix": "backfill",
            }
        finally:
            domain.close()


class _MockEngine:
    """Stand-in for ``Engine`` with only what ``OutboxProcessor`` and ``StreamSubscription`` read."""

    def __init__(self, domain):
        self.domain = domain
        self.loop = None


class _FakeHandler:
    __name__ = "FakeHandler"
    __module__ = "tests.domain"
    __qualname__ = "FakeHandler"


@pytest.mark.no_test_domain
class TestPriorityLanesConsumersReadDefault:
    # These tests fail when a runtime .get() fallback differs from the
    # _default_config() default.

    def test_outbox_processor_reads_default_lanes_config(self):
        domain = Domain(config=_default_config())
        processor = OutboxProcessor(_MockEngine(domain), "default", "default")

        assert processor._lanes_enabled is False
        assert processor._lane_threshold == 0
        assert processor._backfill_suffix == "backfill"

    def test_stream_subscription_reads_default_lanes_config(self):
        domain = Domain(config=_default_config())
        subscription = StreamSubscription(
            engine=_MockEngine(domain),
            stream_category="orders",
            handler=_FakeHandler,
        )

        assert subscription._lanes_enabled is False
        assert subscription._backfill_suffix == "backfill"


@pytest.mark.no_test_domain
class TestPriorityLanesMustBeATable:
    # A reader's first guess is priority_lanes = true, so the error names the key
    # and the fix. Every documented example writes [server.priority_lanes] with
    # enabled inside it. Without the check, validation would fail with a bare
    # AttributeError: 'bool' object has no attribute 'get'.

    def test_a_scalar_names_the_key_and_shows_the_table_form(self):
        domain = Domain(name="ScalarLanes", root_path=".")
        domain.config["server"]["priority_lanes"] = True

        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        message = str(exc.value)
        assert "server.priority_lanes must be a table" in message
        assert "[server.priority_lanes]" in message
        assert "enabled = true" in message

    def test_the_reported_type_is_the_one_configured(self):
        domain = Domain(name="StringLanes", root_path=".")
        domain.config["server"]["priority_lanes"] = "enabled"

        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        assert "got str" in str(exc.value)

    def test_a_table_still_initializes(self):
        domain = Domain(name="TableLanes", root_path=".")
        domain.config["server"]["priority_lanes"] = {"enabled": True}

        domain.init(traverse=False)

        assert domain.config["server"]["priority_lanes"]["enabled"] is True

    @pytest.mark.parametrize("falsy", [False, 0, ""])
    def test_a_falsy_scalar_is_rejected_too(self, falsy):
        # A user is likelier to write priority_lanes = false than = true. A
        # truthiness check would accept false and reject true. The user would turn
        # lanes off with no error, then get an error when they turn lanes on.
        domain = Domain(name="FalsyLanes", root_path=".")
        domain.config["server"]["priority_lanes"] = falsy

        with pytest.raises(ConfigurationError, match="must be a table"):
            domain.init(traverse=False)

    def test_an_empty_table_is_accepted(self):
        # An empty table configures nothing, so the check has nothing to reject.
        domain = Domain(name="EmptyLanes", root_path=".")
        domain.config["server"]["priority_lanes"] = {}

        domain.init(traverse=False)

        assert domain.config["server"]["priority_lanes"] == {}

    def test_the_key_being_absent_is_accepted(self):
        domain = Domain(name="AbsentLanes", root_path=".")
        domain.config["server"].pop("priority_lanes", None)

        domain.init(traverse=False)

        assert "priority_lanes" not in domain.config["server"]
