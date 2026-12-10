"""``Domain.init()`` and ``Domain.check()`` reject two events or commands with one class name.

The type string ``Domain.ClassName.vN`` leaves out the module and the
aggregate, so two such classes share one base type at any versions.
"""

import importlib.util
import sys
import types

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.command_handler import BaseCommandHandler
from protean.core.event import BaseEvent
from protean.core.upcaster import BaseUpcaster
from protean.exceptions import ConfigurationError
from protean.fields import Identifier, String
from protean.utils.mixins import handle

from .duplicate_names import billing, same_module, shipping


class Account(BaseAggregate):
    name: String()


class Shipment(BaseAggregate):
    name: String()


class UpcastBillingShipped(BaseUpcaster):
    def upcast(self, data):
        return data


class UpcastShippingShipped(BaseUpcaster):
    def upcast(self, data):
        return data


class LedgerFactEvent(BaseEvent):
    account_id = Identifier(required=True)


class _FlowTransition(BaseEvent):
    account_id = Identifier(required=True)


class CloseHandler(BaseCommandHandler):
    @handle(billing.Close)
    def close_account(self, command: billing.Close) -> None:
        pass

    @handle(shipping.Close)
    def close_shipment(self, command: shipping.Close) -> None:
        pass


def _register_shipped_with_upcasters(domain) -> None:
    domain.register(billing.Shipped, part_of=Account)
    domain.register(shipping.Shipped, part_of=Shipment)
    domain.register(
        UpcastBillingShipped,
        event_type=billing.Shipped,
        from_version=1,
        to_version=2,
    )
    domain.register(
        UpcastShippingShipped,
        event_type=shipping.Shipped,
        from_version=1,
        to_version=2,
    )


def _register_flows(domain) -> None:
    domain.register(billing.Invoiced, part_of=Account)
    domain.register(shipping.Dispatched, part_of=Shipment)
    domain.register(billing.Flow)


@pytest.fixture
def domain(test_domain):
    test_domain.register(Account)
    test_domain.register(Shipment)
    return test_domain


B = "tests.domain.duplicate_names.billing"
S = "tests.domain.duplicate_names.shipping"


def _expected(*collisions: str) -> str:
    return (
        "Events and commands in domain `Test` must have unique class names: "
        + "; ".join(collisions)
        + ". Rename one class, or keep the newest version and add an upcaster "
        "from each older one."
    )


def _init_error(domain) -> str:
    with pytest.raises(ConfigurationError) as exc:
        domain.init(traverse=False)
    return exc.value.args[0]["element"]


class TestInitRefusesDuplicateNames:
    def test_two_events_in_two_aggregates(self, domain):
        domain.register(billing.Created, part_of=Account)
        domain.register(shipping.Created, part_of=Shipment)

        assert _init_error(domain) == _expected(
            f"`Created` (event {B}.Created, event {S}.Created)"
        )

    def test_two_commands(self, domain):
        domain.register(billing.Close, part_of=Account)
        domain.register(shipping.Close, part_of=Shipment)

        assert _init_error(domain) == _expected(
            f"`Close` (command {B}.Close, command {S}.Close)"
        )

    def test_an_event_and_a_command(self, domain):
        domain.register(billing.Archived, part_of=Account)
        domain.register(shipping.Archived, part_of=Shipment)

        assert _init_error(domain) == _expected(
            f"`Archived` (command {S}.Archived, event {B}.Archived)"
        )

    def test_an_event_and_a_command_with_one_qualified_name(self, domain):
        domain.register(same_module.ArchiveCommand, part_of=Account)
        domain.register(same_module.ArchivedEvent, part_of=Account)
        m = "tests.domain.duplicate_names.same_module"

        assert _init_error(domain) == _expected(
            f"`Archived` (command {m}.Archived, event {m}.Archived)"
        )

    def test_two_events_at_versions_two_and_three_in_two_aggregates(self, domain):
        domain.register(billing.Renamed, part_of=Account)
        domain.register(shipping.Renamed, part_of=Shipment)

        assert _init_error(domain) == _expected(
            f"`Renamed` (event {B}.Renamed, event {S}.Renamed)"
        )

    def test_two_events_at_versions_one_and_two_in_one_aggregate(self, domain):
        domain.register(billing.Placed, part_of=Account)
        domain.register(shipping.Placed, part_of=Account)

        assert _init_error(domain) == _expected(
            f"`Placed` (event {B}.Placed, event {S}.Placed)"
        )

    def test_name_check_runs_before_the_upcaster_chain_build(self, domain):
        _register_shipped_with_upcasters(domain)

        assert _init_error(domain) == _expected(
            f"`Shipped` (event {B}.Shipped, event {S}.Shipped)"
        )

    def test_message_names_every_colliding_name(self, domain):
        domain.register(billing.Created, part_of=Account)
        domain.register(shipping.Created, part_of=Shipment)
        domain.register(billing.Close, part_of=Account)
        domain.register(shipping.Close, part_of=Shipment)

        assert _init_error(domain) == _expected(
            f"`Close` (command {B}.Close, command {S}.Close)",
            f"`Created` (event {B}.Created, event {S}.Created)",
        )

    def test_fact_events_of_two_aggregates_with_one_name(self, domain):
        domain.register(billing.Ledger, fact_events=True)
        domain.register(shipping.Ledger, fact_events=True)

        assert _init_error(domain) == _expected(
            f"`LedgerFactEvent` (fact event of aggregate {B}.Ledger, "
            f"fact event of aggregate {S}.Ledger)"
        )

    def test_an_event_with_the_name_of_a_fact_event(self, domain):
        domain.register(billing.Ledger, fact_events=True)
        domain.register(LedgerFactEvent, part_of=Account)

        assert _init_error(domain) == _expected(
            f"`LedgerFactEvent` (event {__name__}.LedgerFactEvent, "
            f"fact event of aggregate {B}.Ledger)"
        )

    def test_transition_events_of_two_process_managers_with_one_name(self, domain):
        _register_flows(domain)
        domain.register(shipping.Flow)

        assert _init_error(domain) == _expected(
            f"`_FlowTransition` (transition event of process manager {B}.Flow, "
            f"transition event of process manager {S}.Flow)"
        )

    def test_an_event_with_the_name_of_a_transition_event(self, domain):
        _register_flows(domain)
        domain.register(_FlowTransition, part_of=Account)

        assert _init_error(domain) == _expected(
            f"`_FlowTransition` (event {__name__}._FlowTransition, "
            f"transition event of process manager {B}.Flow)"
        )

    def test_one_file_imported_under_two_module_paths(self, domain, monkeypatch):
        alias_name = "tests.domain.duplicate_names_alias"
        spec = importlib.util.spec_from_file_location(alias_name, billing.__file__)
        alias = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, alias_name, alias)
        spec.loader.exec_module(alias)

        domain.register(billing.Created, part_of=Account)
        domain.register(alias.Created, part_of=Shipment)

        assert _init_error(domain) == (
            _expected(f"`Created` (event {B}.Created, event {alias_name}.Created)")
            + f" `{B}.Created` and `{alias_name}.Created` are one class imported "
            "under two module paths. Import each module under one path."
        )

    def test_a_class_from_a_module_with_no_file(self, domain, monkeypatch):
        module_name = "tests.domain.duplicate_names_no_file"
        module = types.ModuleType(module_name)
        monkeypatch.setitem(sys.modules, module_name, module)
        created = type(
            "Created",
            (BaseEvent,),
            {"__module__": module_name, "__annotations__": {"name": String()}},
        )

        domain.register(billing.Created, part_of=Account)
        domain.register(created, part_of=Shipment)

        assert _init_error(domain) == _expected(
            f"`Created` (event {B}.Created, event {module_name}.Created)"
        )

    def test_upcaster_for_another_class_with_a_registered_name(self, domain):
        domain.register(billing.Shipped, part_of=Account)
        domain.register(
            UpcastShippingShipped,
            event_type=shipping.Shipped,
            from_version=1,
            to_version=2,
        )

        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        assert exc.value.args[0] == (
            f"Upcaster `{__name__}.UpcastShippingShipped` targets "
            f"`{S}.Shipped`, which is not registered with domain `Test`. The "
            "registered event or command named `Shipped` is another class."
        )

    def test_upcaster_for_an_external_event_with_a_registered_name(self, domain):
        domain.register(billing.Shipped, part_of=Account)
        domain.register_external_event(shipping.Shipped, "Shipping.Shipped.v2")
        domain.register(
            UpcastShippingShipped,
            event_type=shipping.Shipped,
            from_version=1,
            to_version=2,
        )

        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        assert exc.value.args[0] == (
            f"Upcaster `{__name__}.UpcastShippingShipped` targets "
            f"`{S}.Shipped`, which is not registered with domain `Test`. The "
            "registered event or command named `Shipped` is another class."
        )


class TestCheckReportsDuplicateNames:
    def test_check_returns_fail_with_the_collision(self, domain):
        domain.register(billing.Created, part_of=Account)
        domain.register(shipping.Created, part_of=Shipment)

        result = domain.check(traverse=False)

        assert result["status"] == "fail"
        assert result["errors"] == [
            {
                "code": "ConfigurationError",
                "element": "_validate_unique_type_names",
                "level": "error",
                "message": _expected(
                    f"`Created` (event {B}.Created, event {S}.Created)"
                ),
            }
        ]

    def test_check_reports_only_the_collision_with_upcasters(self, domain):
        _register_shipped_with_upcasters(domain)

        result = domain.check(traverse=False)

        assert [e["message"] for e in result["errors"]] == [
            _expected(f"`Shipped` (event {B}.Shipped, event {S}.Shipped)")
        ]

    def test_check_does_not_raise_for_one_handler_of_two_commands(self, domain):
        domain.register(billing.Close, part_of=Account)
        domain.register(shipping.Close, part_of=Account)
        domain.register(CloseHandler, part_of=Account)

        result = domain.check(traverse=False)

        assert [e["message"] for e in result["errors"]] == [
            _expected(f"`Close` (command {B}.Close, command {S}.Close)")
        ]

    def test_check_matches_init_on_a_transition_event_name(self, domain):
        _register_flows(domain)
        domain.register(_FlowTransition, part_of=Account)

        result = domain.check(traverse=False)

        assert [e["message"] for e in result["errors"]] == [
            _expected(
                f"`_FlowTransition` (event {__name__}._FlowTransition, "
                f"transition event of process manager {B}.Flow)"
            )
        ]


class TestDistinctNamesPass:
    def test_distinct_event_and_command_names(self, domain):
        domain.register(billing.Created, part_of=Account)
        domain.register(shipping.Close, part_of=Shipment)

        domain.init(traverse=False)

        assert billing.Created.__type__ == "Test.Created.v1"
        assert shipping.Close.__type__ == "Test.Close.v1"

    def test_one_event_class_with_an_upcaster_from_its_older_version(self, domain):
        domain.register(billing.Shipped, part_of=Account)
        domain.register(
            UpcastBillingShipped,
            event_type=billing.Shipped,
            from_version=1,
            to_version=2,
        )

        domain.init(traverse=False)

        assert billing.Shipped.__type__ == "Test.Shipped.v2"

    def test_check_reports_no_collision_for_distinct_names(self, domain):
        domain.register(billing.Created, part_of=Account)
        domain.register(shipping.Close, part_of=Shipment)

        result = domain.check(traverse=False)

        assert all(
            e["element"] != "_validate_unique_type_names" for e in result["errors"]
        )

    def test_external_event_with_a_registered_class_name(self, domain):
        domain.register(billing.Created, part_of=Account)
        domain.register_external_event(shipping.Created, "Shipping.Created.v1")

        domain.init(traverse=False)

        assert billing.Created.__type__ == "Test.Created.v1"
        assert domain._events_and_commands["Shipping.Created.v1"] is shipping.Created
