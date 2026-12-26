import json
from typing import Annotated

import pytest

from protean import (
    Aggregate,
    Command,
    Domain,
    Entity,
    Event,
    EventHandler,
    Index,
    ProcessManager,
    Projection,
    ValueObject,
    handle,
)
from protean.core.aggregate import apply
from protean.exceptions import IncorrectUsageError
from protean.fields import auto, field
from protean.fields.simple import Float, Identifier, String
from protean.ir import SCHEMA_VERSION
from protean.ir.builder import IRBuilder
from protean.ir.constants import (
    CANONICAL_EXCLUDED_KEYS,
    VOLATILE_IR_KEYS,
    canonical_ir,
    canonical_ir_json,
)
from protean.ir.diff import diff_ir
from tests.ir.elements import build_cluster_test_domain
from tests.ir.support import shared_order_id
from tests.ir.support import shared_types as shared


@pytest.mark.no_test_domain
class TestIRTopLevelStructure:
    @pytest.fixture(autouse=True)
    def setup(self):
        self.domain = Domain(name="TestDomain")
        self.domain.init(traverse=False)
        self.ir = self.domain.to_ir()

    def test_has_all_required_keys(self):
        required = [
            "$schema",
            "ir_version",
            "generated_at",
            "checksum",
            "domain",
            "clusters",
            "projections",
            "flows",
            "elements",
            "diagnostics",
        ]
        for key in required:
            assert key in self.ir, f"Missing required key: {key}"

    def test_schema_uri(self):
        assert (
            self.ir["$schema"]
            == f"https://docs.proteanhq.com/assets/ir/v{SCHEMA_VERSION}/schema.json"
        )

    def test_ir_version(self):
        assert self.ir["ir_version"] == SCHEMA_VERSION

    def test_generated_at_format(self):
        # An ISO 8601 UTC timestamp ends in Z.
        ts = self.ir["generated_at"]
        assert ts.endswith("Z")
        assert "T" in ts

    def test_contracts_section_present(self):
        assert "contracts" in self.ir
        assert "events" in self.ir["contracts"]

    def test_flows_subsections(self):
        flows = self.ir["flows"]
        assert "domain_services" in flows
        assert "process_managers" in flows
        assert "subscribers" in flows


@pytest.mark.no_test_domain
class TestDomainMetadata:
    @pytest.fixture(autouse=True)
    def setup(self):
        self.domain = Domain(name="My Ordering Service")
        self.domain.init(traverse=False)
        self.ir = self.domain.to_ir()

    def test_name(self):
        assert self.ir["domain"]["name"] == "My Ordering Service"

    def test_normalized_name(self):
        assert self.ir["domain"]["normalized_name"] == "my_ordering_service"

    def test_camel_case_name(self):
        assert self.ir["domain"]["camel_case_name"] == "MyOrderingService"

    def test_identity_strategy_default(self):
        assert self.ir["domain"]["identity_strategy"] == "uuid"

    def test_identity_type_default(self):
        assert self.ir["domain"]["identity_type"] == "string"

    def test_event_processing_present(self):
        assert self.ir["domain"]["event_processing"] in ("sync", "async")

    def test_command_processing_present(self):
        assert self.ir["domain"]["command_processing"] in ("sync", "async")

    def test_metadata_keys_sorted_alphabetically(self):
        keys = list(self.ir["domain"].keys())
        assert keys == sorted(keys)


@pytest.mark.no_test_domain
class TestChecksum:
    def test_checksum_format(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)
        ir = domain.to_ir()
        assert ir["checksum"].startswith("sha256:")
        # The checksum is "sha256:", 7 characters, and then 64 hex digits.
        assert len(ir["checksum"]) == 71

    def test_checksum_deterministic(self):
        domain = Domain(name="Determinism")
        domain.init(traverse=False)

        ir1 = domain.to_ir()
        ir2 = domain.to_ir()

        ir1_copy = {k: v for k, v in ir1.items() if k != "generated_at"}
        ir2_copy = {k: v for k, v in ir2.items() if k != "generated_at"}

        assert json.dumps(ir1_copy, sort_keys=True) == json.dumps(
            ir2_copy, sort_keys=True
        )
        assert ir1["checksum"] == ir2["checksum"]

    def test_checksum_changes_with_content(self):
        d1 = Domain(name="Alpha")
        d1.init(traverse=False)
        d2 = Domain(name="Beta")
        d2.init(traverse=False)
        assert d1.to_ir()["checksum"] != d2.to_ir()["checksum"]

    def test_checksum_ignores_every_volatile_key(self):
        """``ir check`` once called a domain stale when only the framework version differed.

        ``ir diff`` reported no change for the same two IRs.
        """
        domain = Domain(name="Volatile")
        domain.init(traverse=False)
        ir = domain.to_ir()
        baseline = IRBuilder._compute_checksum(ir)

        sentinels = {
            "$schema": "https://docs.proteanhq.com/assets/ir/v9.9.9/schema.json",
            "ir_version": "9.9.9",
            "generated_at": "2099-01-01T00:00:00Z",
            "checksum": "sha256:deadbeef",
            "elements": {"mutated": True},
        }
        # Every excluded key has a sentinel value to mutate.
        assert set(sentinels) == set(VOLATILE_IR_KEYS)

        for key, value in sentinels.items():
            bumped = dict(ir)
            bumped[key] = value
            assert IRBuilder._compute_checksum(bumped) == baseline, (
                f"checksum changed when only volatile key {key!r} was mutated"
            )

    def test_checksum_and_diff_agree_on_volatile_only_change(self):
        domain = Domain(name="Lockstep")
        domain.init(traverse=False)
        ir = domain.to_ir()

        bumped = dict(ir)
        bumped["ir_version"] = "9.9.9"
        bumped["$schema"] = "https://docs.proteanhq.com/assets/ir/v9.9.9/schema.json"
        bumped["generated_at"] = "2099-01-01T00:00:00Z"

        assert diff_ir(ir, bumped)["summary"]["has_changes"] is False
        assert IRBuilder._compute_checksum(bumped) == IRBuilder._compute_checksum(ir)

    def test_checksum_ignores_teaching_skills_on_diagnostics(self):
        """``teaching_skills`` is present only when the DX pack is installed.

        A checksum that counted the key would call one domain STALE on a CI runner
        without the pack. It would do the same after an upgrade from a release that
        never wrote the key.
        """
        domain = Domain(name="TeachingSkills")
        domain.init(traverse=False)
        ir = domain.to_ir()

        ir["diagnostics"] = [
            {"code": "AGGREGATE_NO_INVARIANTS", "element": "app.Order", "level": "info"}
        ]
        without_pack = IRBuilder._compute_checksum(ir)

        ir["diagnostics"] = [
            {
                "code": "AGGREGATE_NO_INVARIANTS",
                "element": "app.Order",
                "level": "info",
                "teaching_skills": ["protean-overview"],
            }
        ]
        with_pack = IRBuilder._compute_checksum(ir)

        assert with_pack == without_pack


class Ledger(Aggregate):
    name = String(max_length=50)


@pytest.mark.no_test_domain
class TestCanonicalIR:
    @pytest.fixture(autouse=True)
    def setup(self):
        self.domain = Domain(name="Canonical")
        self.domain.init(traverse=False)
        self.ir = self.domain.to_ir()
        yield
        self.domain.close()

    def test_strips_only_generated_at(self):
        assert frozenset({"generated_at"}) == CANONICAL_EXCLUDED_KEYS
        canonical = canonical_ir(self.ir)
        assert "generated_at" not in canonical
        for key in ("$schema", "ir_version", "checksum", "elements"):
            assert key in canonical, f"canonical output dropped {key!r}"

    def test_does_not_mutate_input(self):
        canonical_ir(self.ir)
        assert "generated_at" in self.ir

    def test_stable_across_regenerations(self):
        ir2 = self.domain.to_ir()
        ir2["generated_at"] = "2099-01-01T00:00:00Z"
        assert ir2 != self.ir
        assert canonical_ir_json(ir2) == canonical_ir_json(self.ir)

    def test_changes_when_the_contract_changes(self):

        self.domain.register(Ledger)

        self.domain.init(traverse=False)

        assert canonical_ir_json(self.domain.to_ir()) != canonical_ir_json(self.ir)

    def test_checksum_survives_canonicalization(self):
        """The staleness check reads ``checksum`` from the canonical baseline."""
        assert canonical_ir(self.ir)["checksum"] == self.ir["checksum"]

    def test_diff_sees_no_change_between_canonical_and_full(self):
        assert (
            diff_ir(canonical_ir(self.ir), self.ir)["summary"]["has_changes"] is False
        )

    def test_json_is_sorted_and_deterministic(self):
        text = canonical_ir_json(self.ir)
        assert "generated_at" not in json.loads(text)
        assert json.dumps(json.loads(text), indent=2, sort_keys=True) == text
        assert canonical_ir_json(self.domain.to_ir()) == text


@pytest.mark.no_test_domain
class TestIRBuilderDirect:
    def test_builder_produces_same_as_domain_method(self):
        domain = Domain(name="Direct")
        domain.init(traverse=False)
        ir_via_method = domain.to_ir()
        ir_via_builder = IRBuilder(domain).build()

        ir_via_method.pop("generated_at")
        ir_via_builder.pop("generated_at")
        ir_via_method.pop("checksum")
        ir_via_builder.pop("checksum")

        assert ir_via_method == ir_via_builder


class OrderPlaced(Event, part_of="Order"):
    order_id = Identifier(required=True)


class Order(Aggregate):
    total = Float(default=0.0)


class OrderHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_placed(self, event):
        pass


class OrderFlow(ProcessManager, stream_categories=["order"]):
    order_id = Identifier()
    status = String(default="new")

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_placed(self, event):
        self.status = "placed"
        self.mark_as_complete()


class AccountOpened(Event, part_of="Account"):
    holder = String(required=True)


class Account(Aggregate, event_sourced=True, fact_events=True):
    holder = String(max_length=100, required=True)

    @apply
    def opened(self, event: AccountOpened) -> None:
        self.holder = event.holder


class OrderAudited(Event, part_of=Order):
    order_id = Identifier(required=True)


class AccountWithoutFactEvents(Aggregate, event_sourced=True):
    holder = String(max_length=100)


class AccountClosed(Event, part_of=AccountWithoutFactEvents):
    reason = String()


class AccountAudited(Event, part_of=AccountWithoutFactEvents):
    holder = String()


@pytest.mark.no_test_domain
class TestDiagnosticsSkipAutoGeneratedEvents:
    def test_process_manager_transition_event_is_not_flagged_unhandled(self):
        domain = Domain(name="PMDiag", root_path=".")
        try:
            domain.register(OrderPlaced)

            domain.register(Order)

            domain.register(OrderHandler)

            domain.register(OrderFlow)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()
            unhandled = [d for d in ir["diagnostics"] if d["code"] == "UNHANDLED_EVENT"]
            assert unhandled == []
        finally:
            domain.close()

    def test_fact_event_needs_no_apply_handler(self):
        domain = Domain(name="ESFact", root_path=".")
        try:
            domain.register(AccountOpened)

            domain.register(Account)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()
            missing = [
                d for d in ir["diagnostics"] if d["code"] == "ES_EVENT_MISSING_APPLY"
            ]
            assert missing == []
        finally:
            domain.close()

    def test_auto_generated_event_is_not_flagged_unhandled(self):
        domain = Domain(name="AutoGenDiag", root_path=".")
        try:
            domain.register(Order)

            domain.register(OrderPlaced)

            domain.register(OrderAudited, auto_generated=True)
            domain.init(traverse=False)
            ir = IRBuilder(domain).build()
            unhandled = [
                d["element"]
                for d in ir["diagnostics"]
                if d["code"] == "UNHANDLED_EVENT"
            ]
            assert unhandled == [f"{__name__}.OrderPlaced"]
        finally:
            domain.close()

    def test_auto_generated_event_needs_no_apply_handler(self):
        domain = Domain(name="AutoGenApply", root_path=".")
        try:
            domain.register(AccountWithoutFactEvents)

            domain.register(AccountClosed)

            domain.register(AccountAudited, auto_generated=True)
            domain.init(traverse=False)
            ir = IRBuilder(domain).build()
            missing = [
                d["element"]
                for d in ir["diagnostics"]
                if d["code"] == "ES_EVENT_MISSING_APPLY"
            ]
            assert missing == [f"{__name__}.AccountClosed"]
        finally:
            domain.close()


class Customer(Aggregate):
    name = String(max_length=100, required=True)


class PhoneNumber(ValueObject, part_of=Customer):
    number = String(max_length=20, required=True)
    country_code = String(max_length=5, default="+1")


@pytest.mark.no_test_domain
class TestValueObjectClusterMapping:
    def test_value_object_with_explicit_part_of_joins_that_cluster(self):
        domain = Domain(name="VOPart", root_path=".")
        try:
            domain.register(Customer)

            domain.register(PhoneNumber)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()
            cluster = next(
                c
                for c in ir["clusters"].values()
                if c["aggregate"]["name"] == "Customer"
            )
            assert list(cluster["value_objects"]) == [
                f"{PhoneNumber.__module__}.{PhoneNumber.__qualname__}"
            ]
        finally:
            domain.close()


def _short_code():
    type Clash = Annotated[str, field(max_length=5)]
    return Clash


def _long_code():
    type Clash = Annotated[str, field(max_length=9)]
    return Clash


def _aggregate_fqns(ir: dict) -> dict[str, str]:
    return {
        cluster["aggregate"]["name"]: name for name, cluster in ir["clusters"].items()
    }


@pytest.mark.no_test_domain
class TestSharedTypesSection:
    def test_every_element_kind_shares_one_entry(self):
        class Order(Aggregate):
            contact: shared.Email

        class Line(Entity):
            contact: shared.Email

        class Card(ValueObject):
            contact: shared.Email

        class PlaceOrder(Command):
            contact: shared.Email

        class OrderPlaced(Event):
            contact: shared.Email

        class OrderSummary(Projection):
            summary_id: str = field(identifier=True, max_length=36)
            contact: shared.Email

        placed = {"part_of": Order}
        ir = shared.build_ir(
            Order,
            (Line, placed),
            (Card, placed),
            (PlaceOrder, placed),
            (OrderPlaced, placed),
            OrderSummary,
        )
        name = shared.fqn(shared.Email)
        assert ir["shared_types"] == {
            name: {
                "description": "Contact address",
                "max_length": 254,
                "name": "Email",
                "targets": [],
                "type": "String",
            }
        }
        (cluster,) = ir["clusters"].values()
        elements = [cluster["aggregate"]]
        for section in ("entities", "value_objects", "commands", "events"):
            elements.extend(cluster[section].values())
        elements.extend(
            projection["projection"] for projection in ir["projections"].values()
        )
        assert len(elements) == 6
        for element in elements:
            assert element["fields"]["contact"]["shared_type"] == name

    def test_two_modules_can_each_declare_the_same_name(self):
        class Order(Aggregate):
            order_id: shared.OrderId = field(identifier=True)
            legacy_id: shared_order_id.OrderId

        section = shared.build_ir(Order)["shared_types"]
        assert {
            name: (entry["name"], entry["max_length"])
            for name, entry in section.items()
        } == {
            "tests.ir.support.shared_types.OrderId": ("OrderId", 8),
            "tests.ir.support.shared_order_id.OrderId": ("OrderId", 12),
        }

    def test_two_different_types_with_one_qualified_name_raise(self):
        short, long = _short_code(), _long_code()

        class Order(Aggregate):
            first: short
            second: long

        with pytest.raises(IncorrectUsageError, match="`Clash`"):
            shared.build_ir(Order)

    def test_two_equal_types_with_one_qualified_name_share_an_entry(self):
        first_code, second_code = _short_code(), _short_code()
        assert first_code is not second_code

        class Order(Aggregate):
            first: first_code
            second: second_code

        assert list(shared.build_ir(Order)["shared_types"]) == [shared.fqn(first_code)]

    def test_targets_lists_each_aggregate_keyed_by_the_type(self):
        class OrderPayment(Aggregate):
            order_id: shared.BareId = auto(identifier=True)

        class Order(Aggregate):
            order_id: shared.BareId = auto(identifier=True)

        ir = shared.build_ir(OrderPayment, Order)
        fqns = _aggregate_fqns(ir)
        assert ir["shared_types"][shared.fqn(shared.BareId)]["targets"] == [
            fqns["Order"],
            fqns["OrderPayment"],
        ]

    def test_an_item_type_lists_the_aggregate_keyed_by_it(self):
        class Customer(Aggregate):
            customer_id: shared.CustomerId = field(identifier=True)

        class Segment(Aggregate):
            customer_ids: list[shared.CustomerId]

        ir = shared.build_ir(Customer, Segment)
        assert ir["shared_types"][shared.fqn(shared.CustomerId)]["targets"] == [
            _aggregate_fqns(ir)["Customer"]
        ]

    def test_an_abstract_aggregate_is_a_target(self):
        class Base(Aggregate):
            order_id: shared.BareId = auto(identifier=True)

        class Order(Base):
            note: str = field(max_length=5)

        ir = shared.build_ir((Base, {"abstract": True}), Order)
        fqns = _aggregate_fqns(ir)
        assert ir["shared_types"][shared.fqn(shared.BareId)]["targets"] == [
            fqns["Base"],
            fqns["Order"],
        ]

    def test_a_quoted_type_that_names_two_classes_raises(self):
        def city_order():
            class Address(ValueObject):
                city: str

            class Order(Aggregate):
                ship_to: shared.QuotedAddress

            return Address, Order

        def zip_invoice():
            class Address(ValueObject):
                zip_code: str

            class Invoice(Aggregate):
                ship_to: shared.QuotedAddress

            return Address, Invoice

        (entry,) = shared.build_ir(*city_order())["shared_types"].values()
        assert "city_order" in entry["target"]
        with pytest.raises(IncorrectUsageError, match="`QuotedAddress`.*quotes"):
            shared.build_ir(*city_order(), *zip_invoice())

    def test_an_entity_adds_no_target(self):
        class Order(Aggregate):
            note: str = field(max_length=5)

        class Line(Entity):
            line_id: shared.BareId = auto(identifier=True)

        ir = shared.build_ir(Order, (Line, {"part_of": Order}))
        assert ir["shared_types"][shared.fqn(shared.BareId)]["targets"] == []

    def test_a_chain_adds_the_target_to_the_type_the_identifier_names(self):
        class Order(Aggregate):
            order_id: shared.WorkOrderId = auto(identifier=True)

        ir = shared.build_ir(Order)
        assert ir["shared_types"] == {
            shared.fqn(shared.BareId): {
                "name": "BareId",
                "targets": [],
                "type": "String",
            },
            shared.fqn(shared.WorkOrderId): {
                "max_length": 36,
                "name": "WorkOrderId",
                "shared_type": shared.fqn(shared.BareId),
                "targets": [_aggregate_fqns(ir)["Order"]],
            },
        }

    def test_an_indexed_field_takes_the_length_of_its_shared_type(self):
        class Order(Aggregate):
            code: shared.Code
            note: shared.Tags

        ir = shared.build_ir((Order, {"indexes": [Index("code")]}))
        assert ir["shared_types"][shared.fqn(shared.Code)]["max_length"] == 20
        assert "UNBOUNDED_INDEXED_STRING" not in {d["code"] for d in ir["diagnostics"]}

    def test_a_diagnostic_reads_the_type_of_the_shared_type(self):
        class Order(Aggregate):
            payload: shared.Payload

        ir = shared.build_ir((Order, {"indexes": [Index("payload")]}))
        findings = [
            d for d in ir["diagnostics"] if d["code"] == "UNBOUNDED_INDEXED_STRING"
        ]
        assert len(findings) == 1
        assert "payload" in findings[0]["message"]

    def test_a_domain_with_no_shared_type_keeps_its_checksum(self):
        ir = IRBuilder(build_cluster_test_domain()).build()
        assert "shared_types" not in ir
        # A new key on an entry with no shared type would change this value.
        assert ir["checksum"] == (
            "sha256:6676826267c49b2e546f9bdefd0248bfaa1ce41e3ed19a0961456b0a16db05a9"
        )
