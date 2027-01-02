import json
from enum import Enum
from typing import Any

import jsonschema
import pytest

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    ProcessManager,
    Projection,
    Projector,
    handle,
)
from protean.fields import auto, field
from protean.ir import SCHEMA_PATH, load_schema
from protean.ir.builder import IRBuilder
from protean.server.subscription.profiles import SubscriptionProfile, SubscriptionType
from protean.utils import fqn


def _build_domain(
    sub_type: Any = None,
    sub_profile: Any = None,
    custom_profiles: dict[str, Any] | None = None,
) -> tuple[Domain, list[type]]:
    """Build a domain whose four subscribing elements share the given options.

    Returns the domain and the four element classes: an event handler, a
    command handler, a projector and a process manager.
    """
    domain = Domain(name="SubscriptionNorm", root_path=".")
    domain.config["outbox"]["enabled"] = True
    # An outbox needs a reader, and some of these handlers read the event store.
    domain.config["outbox"]["external_brokers"] = ["partner"]
    domain.config["brokers"]["partner"] = {"provider": "inline"}
    if custom_profiles is not None:
        domain.config["server"]["profiles"] = custom_profiles

    options: dict[str, Any] = {}
    if sub_type is not None:
        options["subscription_type"] = sub_type
    if sub_profile is not None:
        options["subscription_profile"] = sub_profile

    class Ledger(Aggregate, domain=domain):
        name: str | None = field(max_length=50, default=None)

    class LedgerOpened(Event, part_of=Ledger, domain=domain):
        ledger_id: str

    class OpenLedger(Command, part_of=Ledger, domain=domain):
        ledger_id: str

    class LedgerEventHandler(EventHandler, domain=domain, part_of=Ledger, **options):
        @handle(LedgerOpened)
        def on_opened(self, event: LedgerOpened) -> None:
            pass

    class LedgerCommandHandler(
        CommandHandler, domain=domain, part_of=Ledger, **options
    ):
        @handle(OpenLedger)
        def open(self, command: OpenLedger) -> None:
            pass

    class LedgerView(Projection, domain=domain):
        ledger_id: str = auto(identifier=True)

    class LedgerViewProjector(
        Projector,
        domain=domain,
        projector_for=LedgerView,
        aggregates=[Ledger],
        **options,
    ):
        @handle(LedgerOpened)
        def on_opened(self, event: LedgerOpened) -> None:
            pass

    class LedgerFlow(
        ProcessManager, domain=domain, stream_categories=["ledger"], **options
    ):
        ledger_id: str | None = None

        @handle(LedgerOpened, start=True, correlate="ledger_id")
        def on_opened(self, event: LedgerOpened) -> None:
            self.ledger_id = event.ledger_id

    domain.init(traverse=False)
    return domain, [
        LedgerEventHandler,
        LedgerCommandHandler,
        LedgerViewProjector,
        LedgerFlow,
    ]


def _subscriptions(ir: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return every element's subscription block in the IR, keyed by FQN."""
    found: dict[str, dict[str, Any]] = {}
    for cluster in ir["clusters"].values():
        for kind in ("command_handlers", "event_handlers"):
            for element_fqn, entry in cluster[kind].items():
                found[element_fqn] = entry["subscription"]
    for projection in ir["projections"].values():
        for element_fqn, entry in projection["projectors"].items():
            found[element_fqn] = entry["subscription"]
    for element_fqn, entry in ir["flows"]["process_managers"].items():
        found[element_fqn] = entry["subscription"]
    return found


def _build_subscriptions(
    sub_type: Any = None,
    sub_profile: Any = None,
    custom_profiles: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    domain, elements = _build_domain(sub_type, sub_profile, custom_profiles)
    subscriptions = _subscriptions(IRBuilder(domain).build())
    assert set(subscriptions) == {fqn(cls) for cls in elements}
    return subscriptions


@pytest.mark.no_test_domain
class TestSubscriptionOptionSpelling:
    def test_string_options_are_recorded(self):
        subscriptions = _build_subscriptions("event_store", "production")

        for subscription in subscriptions.values():
            assert subscription == {
                "config": {},
                "profile": "production",
                "type": "event_store",
            }

    def test_enum_options_match_string_options(self):
        from_enums = _build_subscriptions(
            SubscriptionType.EVENT_STORE, SubscriptionProfile.PRODUCTION
        )
        from_strings = _build_subscriptions("event_store", "production")

        assert from_enums == from_strings

    def test_upper_case_type_is_lower_cased(self):
        subscriptions = _build_subscriptions(sub_type="EVENT_STORE")

        for subscription in subscriptions.values():
            assert subscription["type"] == "event_store"

    def test_unset_options_are_recorded_as_null(self):
        subscriptions = _build_subscriptions()

        for subscription in subscriptions.values():
            assert subscription == {"config": {}, "profile": None, "type": None}

    def test_empty_strings_are_recorded_as_null(self):
        subscriptions = _build_subscriptions("", "")

        for subscription in subscriptions.values():
            assert subscription == {"config": {}, "profile": None, "type": None}

    def test_unknown_type_is_recorded_lower_cased(self):
        subscriptions = _build_subscriptions(sub_type="Kafka")

        for subscription in subscriptions.values():
            assert subscription["type"] == "kafka"

    def test_enum_value_is_lower_cased(self):
        class Source(Enum):
            STREAM = "Stream"

        subscriptions = _build_subscriptions(sub_type=Source.STREAM)

        for subscription in subscriptions.values():
            assert subscription["type"] == "stream"

    def test_other_value_is_recorded_as_lower_cased_text(self):
        subscriptions = _build_subscriptions(sub_profile=False)

        for subscription in subscriptions.values():
            assert subscription["profile"] == "false"


@pytest.mark.no_test_domain
class TestMetaKeepsDeclaredValue:
    def test_enum_stays_an_enum(self):
        _, elements = _build_domain(sub_type=SubscriptionType.EVENT_STORE)

        for cls in elements:
            assert cls.meta_.subscription_type is SubscriptionType.EVENT_STORE

    def test_string_keeps_its_case(self):
        _, elements = _build_domain(sub_type="EVENT_STORE", sub_profile="PRODUCTION")

        for cls in elements:
            assert cls.meta_.subscription_type == "EVENT_STORE"
            assert cls.meta_.subscription_profile == "PRODUCTION"


NIGHTLY_PROFILE = {"nightly": {"inherits": "batch", "messages_per_tick": 50}}


@pytest.mark.no_test_domain
class TestCustomProfile:
    def test_custom_profile_is_recorded_and_validates(self):
        domain, _ = _build_domain(
            sub_profile="nightly", custom_profiles=NIGHTLY_PROFILE
        )
        ir = IRBuilder(domain).build()

        subscriptions = _subscriptions(ir)
        assert len(subscriptions) == 4
        for subscription in subscriptions.values():
            assert subscription["profile"] == "nightly"
        jsonschema.validate(ir, load_schema())

    def test_custom_profile_name_is_lower_cased(self):
        subscriptions = _build_subscriptions(
            sub_profile="Nightly", custom_profiles=NIGHTLY_PROFILE
        )

        for subscription in subscriptions.values():
            assert subscription["profile"] == "nightly"


def _subscription_schema(version: str) -> dict[str, Any]:
    path = SCHEMA_PATH.parents[1] / f"v{version}" / "schema.json"
    schema = json.loads(path.read_text(encoding="utf-8"))
    return {"$defs": schema["$defs"], "$ref": "#/$defs/subscription"}


@pytest.mark.no_test_domain
class TestSchemaSubscriptionRules:
    def test_unknown_type_fails_current_schema(self):
        schema = _subscription_schema("0.4.0")
        jsonschema.validate({"type": "stream", "profile": None, "config": {}}, schema)

        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(
                {"type": "nightly", "profile": None, "config": {}}, schema
            )

    def test_custom_profile_fails_v030_schema(self):
        schema = _subscription_schema("0.3.0")
        jsonschema.validate({"type": None, "profile": "batch", "config": {}}, schema)

        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(
                {"type": None, "profile": "nightly", "config": {}}, schema
            )
