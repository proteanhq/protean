"""Tests for IR diff — pure dict-based, no Domain needed."""

import copy

import pytest

from protean.fields import field
from protean.ir.diff import diff_ir
from tests.ir.support import shared_types as shared


def _minimal_ir(**overrides: object) -> dict:
    ir: dict = {
        "$schema": "https://protean.dev/ir/v0.1.0/schema.json",
        "checksum": "sha256:abc123",
        "clusters": {},
        "contracts": {"events": []},
        "diagnostics": [],
        "domain": {
            "camel_case_name": "Test",
            "command_processing": "sync",
            "event_processing": "sync",
            "identity_strategy": "uuid",
            "identity_type": "string",
            "name": "Test",
            "normalized_name": "test",
        },
        "elements": {},
        "flows": {
            "domain_services": {},
            "process_managers": {},
            "subscribers": {},
        },
        "generated_at": "2026-01-01T00:00:00",
        "ir_version": "0.1.0",
        "projections": {},
    }
    ir.update(overrides)
    return ir


def _make_cluster(
    name: str,
    fields: dict | None = None,
    events: dict | None = None,
    commands: dict | None = None,
    options: dict | None = None,
    **extra_sections: dict,
) -> dict:
    cluster: dict = {
        "aggregate": {
            "element_type": "AGGREGATE",
            "fields": fields or {},
            "fqn": f"app.{name}",
            "identity_field": "id",
            "invariants": {"post": [], "pre": []},
            "module": "app",
            "name": name,
            "options": options
            or {
                "auto_add_id_field": True,
                "fact_events": False,
                "is_event_sourced": False,
                "limit": 100,
                "provider": "default",
                "schema_name": None,
                "stream_category": None,
            },
        },
        "application_services": {},
        "command_handlers": {},
        "commands": commands or {},
        "database_models": {},
        "entities": {},
        "event_handlers": {},
        "events": events or {},
        "repositories": {},
        "value_objects": {},
    }
    cluster.update(extra_sections)
    return cluster


def _make_event(name: str, fqn: str, fields: dict | None = None) -> dict:
    return {
        "__type__": f"Test.{name}.v1",
        "__version__": 1,
        "element_type": "EVENT",
        "fields": fields or {},
        "fqn": fqn,
        "is_fact_event": False,
        "module": "app",
        "name": name,
        "part_of": "app.Order",
    }


def _make_command(name: str, fqn: str, fields: dict | None = None) -> dict:
    return {
        "__type__": f"Test.{name}.v1",
        "__version__": 1,
        "element_type": "COMMAND",
        "fields": fields or {},
        "fqn": fqn,
        "module": "app",
        "name": name,
        "part_of": "app.Order",
    }


class TestDiffIdentical:
    def test_no_changes(self):
        ir = _minimal_ir()
        result = diff_ir(ir, copy.deepcopy(ir))
        assert result["summary"]["has_changes"] is False

    def test_counts_all_zero(self):
        ir = _minimal_ir()
        result = diff_ir(ir, copy.deepcopy(ir))
        counts = result["summary"]["counts"]
        assert counts["added"] == 0
        assert counts["removed"] == 0
        assert counts["changed"] == 0

    def test_no_breaking_changes(self):
        ir = _minimal_ir()
        result = diff_ir(ir, copy.deepcopy(ir))
        assert result["summary"]["has_breaking_changes"] is False


class TestDiffClusters:
    def test_added_cluster(self):
        left = _minimal_ir()
        right = _minimal_ir(clusters={"app.Order": _make_cluster("Order")})
        result = diff_ir(left, right)
        assert "app.Order" in result["clusters"]["added"]
        assert result["summary"]["counts"]["added"] == 1

    def test_removed_cluster(self):
        left = _minimal_ir(clusters={"app.Order": _make_cluster("Order")})
        right = _minimal_ir()
        result = diff_ir(left, right)
        assert "app.Order" in result["clusters"]["removed"]
        assert result["summary"]["counts"]["removed"] == 1

    def test_unchanged_cluster_not_in_changed(self):
        cluster = _make_cluster("Order")
        left = _minimal_ir(clusters={"app.Order": cluster})
        right = _minimal_ir(clusters={"app.Order": copy.deepcopy(cluster)})
        result = diff_ir(left, right)
        assert result["summary"]["has_changes"] is False


class TestDiffFields:
    def test_added_field(self):
        left_cluster = _make_cluster(
            "Order", fields={"name": {"kind": "standard", "type": "String"}}
        )
        right_cluster = _make_cluster(
            "Order",
            fields={
                "name": {"kind": "standard", "type": "String"},
                "email": {"kind": "standard", "type": "String", "required": True},
            },
        )
        left = _minimal_ir(clusters={"app.Order": left_cluster})
        right = _minimal_ir(clusters={"app.Order": right_cluster})
        result = diff_ir(left, right)
        agg_fields = result["clusters"]["changed"]["app.Order"]["aggregate"]["fields"]
        assert "email" in agg_fields["added"]

    def test_removed_field(self):
        left_cluster = _make_cluster(
            "Order",
            fields={
                "name": {"kind": "standard", "type": "String"},
                "legacy": {"kind": "standard", "type": "String"},
            },
        )
        right_cluster = _make_cluster(
            "Order", fields={"name": {"kind": "standard", "type": "String"}}
        )
        left = _minimal_ir(clusters={"app.Order": left_cluster})
        right = _minimal_ir(clusters={"app.Order": right_cluster})
        result = diff_ir(left, right)
        agg_fields = result["clusters"]["changed"]["app.Order"]["aggregate"]["fields"]
        assert "legacy" in agg_fields["removed"]

    def test_changed_field_attribute(self):
        left_cluster = _make_cluster(
            "Order",
            fields={"name": {"kind": "standard", "type": "String", "max_length": 100}},
        )
        right_cluster = _make_cluster(
            "Order",
            fields={"name": {"kind": "standard", "type": "String", "max_length": 200}},
        )
        left = _minimal_ir(clusters={"app.Order": left_cluster})
        right = _minimal_ir(clusters={"app.Order": right_cluster})
        result = diff_ir(left, right)
        field_change = result["clusters"]["changed"]["app.Order"]["aggregate"][
            "fields"
        ]["changed"]["name"]
        assert field_change["max_length"] == {"left": 100, "right": 200}


class TestDiffFieldsAcrossIRVersions:
    def test_the_raw_delta_shows_what_the_two_irs_record(self):
        """Only the classifier and the contract check read the stored form."""
        old = {"kind": "text", "type": "Text"}
        new = {"kind": "standard", "type": "String", "nullable": True}
        left = _minimal_ir(
            clusters={"app.Order": _make_cluster("Order", fields={"note": old})},
            ir_version="0.4.0",
        )
        right = _minimal_ir(
            clusters={"app.Order": _make_cluster("Order", fields={"note": new})},
            ir_version="0.5.0",
        )

        delta = diff_ir(left, right)["clusters"]["changed"]["app.Order"]
        changed = delta["aggregate"]["fields"]["changed"]["note"]
        assert changed == {
            "kind": {"left": "text", "right": "standard"},
            "type": {"left": "Text", "right": "String"},
            "nullable": {"left": None, "right": True},
        }


class TestDiffClusterSubsections:
    def test_added_event(self):
        event = _make_event("OrderPlaced", "app.OrderPlaced")
        left = _minimal_ir(clusters={"app.Order": _make_cluster("Order")})
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster("Order", events={"app.OrderPlaced": event})
            }
        )
        result = diff_ir(left, right)
        events_diff = result["clusters"]["changed"]["app.Order"]["events"]
        assert "app.OrderPlaced" in events_diff["added"]

    def test_removed_command(self):
        cmd = _make_command("PlaceOrder", "app.PlaceOrder")
        left = _minimal_ir(
            clusters={
                "app.Order": _make_cluster("Order", commands={"app.PlaceOrder": cmd})
            }
        )
        right = _minimal_ir(clusters={"app.Order": _make_cluster("Order")})
        result = diff_ir(left, right)
        cmds_diff = result["clusters"]["changed"]["app.Order"]["commands"]
        assert "app.PlaceOrder" in cmds_diff["removed"]

    def test_changed_event_field(self):
        left_event = _make_event(
            "OrderPlaced",
            "app.OrderPlaced",
            fields={"amount": {"kind": "standard", "type": "Float"}},
        )
        right_event = _make_event(
            "OrderPlaced",
            "app.OrderPlaced",
            fields={"amount": {"kind": "standard", "type": "Integer"}},
        )
        left = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order", events={"app.OrderPlaced": left_event}
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order", events={"app.OrderPlaced": right_event}
                )
            }
        )
        result = diff_ir(left, right)
        event_change = result["clusters"]["changed"]["app.Order"]["events"]["changed"][
            "app.OrderPlaced"
        ]
        assert event_change["fields"]["changed"]["amount"]["type"] == {
            "left": "Float",
            "right": "Integer",
        }


class TestDiffOptions:
    def test_changed_option(self):
        left_opts = {
            "auto_add_id_field": True,
            "fact_events": False,
            "is_event_sourced": False,
            "limit": 100,
            "provider": "default",
            "schema_name": None,
            "stream_category": None,
        }
        right_opts = dict(left_opts, is_event_sourced=True)
        left = _minimal_ir(
            clusters={"app.Order": _make_cluster("Order", options=left_opts)}
        )
        right = _minimal_ir(
            clusters={"app.Order": _make_cluster("Order", options=right_opts)}
        )
        result = diff_ir(left, right)
        opts = result["clusters"]["changed"]["app.Order"]["aggregate"]["options"]
        assert opts["changed"]["is_event_sourced"] == {"left": False, "right": True}


class TestDiffContracts:
    def _contract_event(
        self,
        type_str: str = "Test.OrderPlaced.v1",
        fqn: str = "app.OrderPlaced",
        version: int = 1,
        fields: dict | None = None,
    ) -> dict:
        return {
            "fields": fields or {},
            "fqn": fqn,
            "type": type_str,
            "version": version,
        }

    def test_added_published_event(self):
        left = _minimal_ir()
        right = _minimal_ir(contracts={"events": [self._contract_event()]})
        result = diff_ir(left, right)
        assert len(result["contracts"]["added"]) == 1
        assert result["summary"]["has_breaking_changes"] is False

    def test_removed_published_event_is_breaking(self):
        left = _minimal_ir(contracts={"events": [self._contract_event()]})
        right = _minimal_ir()
        result = diff_ir(left, right)
        assert len(result["contracts"]["removed"]) == 1
        assert result["summary"]["has_breaking_changes"] is True
        breaking = result["contracts"]["breaking_changes"]
        assert breaking[0]["type"] == "contract_event_removed"

    def test_type_change_is_breaking(self):
        left = _minimal_ir(contracts={"events": [self._contract_event()]})
        right = _minimal_ir(
            contracts={"events": [self._contract_event(type_str="Test.OrderPlaced.v2")]}
        )
        result = diff_ir(left, right)
        assert result["summary"]["has_breaking_changes"] is True
        breaking = result["contracts"]["breaking_changes"]
        assert any(b["type"] == "contract_type_changed" for b in breaking)

    def test_removed_field_from_published_event_is_breaking(self):
        left = _minimal_ir(
            contracts={
                "events": [
                    self._contract_event(
                        fields={"amount": {"kind": "standard", "type": "Float"}}
                    )
                ]
            },
        )
        right = _minimal_ir(
            contracts={"events": [self._contract_event(fields={})]},
        )
        result = diff_ir(left, right)
        assert result["summary"]["has_breaking_changes"] is True
        breaking = result["contracts"]["breaking_changes"]
        assert any(
            b["type"] == "contract_field_removed" and b["field"] == "amount"
            for b in breaking
        )

    def test_no_breaking_when_contracts_unchanged(self):
        contract = {"events": [self._contract_event()]}
        left = _minimal_ir(contracts=copy.deepcopy(contract))
        right = _minimal_ir(contracts=copy.deepcopy(contract))
        result = diff_ir(left, right)
        assert result["summary"]["has_breaking_changes"] is False


HASH_A = "sha256:" + "a" * 64
HASH_B = "sha256:" + "b" * 64


def _invariant_diff(left_invariants: dict, right_invariants: dict) -> dict:
    left_cluster = _make_cluster("Order")
    left_cluster["aggregate"]["invariants"] = left_invariants
    right_cluster = _make_cluster("Order")
    right_cluster["aggregate"]["invariants"] = right_invariants
    left = _minimal_ir(clusters={"app.Order": left_cluster})
    right = _minimal_ir(clusters={"app.Order": right_cluster})
    return diff_ir(left, right)


class TestDiffInvariants:
    def test_added_invariant(self):
        result = _invariant_diff(
            {"pre": [], "post": []},
            {"pre": [], "post": [{"name": "total_must_be_positive", "hash": HASH_A}]},
        )
        inv = result["clusters"]["changed"]["app.Order"]["aggregate"]["invariants"]
        assert inv == {"post": {"added": ["total_must_be_positive"]}}

    def test_removed_invariant(self):
        result = _invariant_diff(
            {"pre": [{"name": "check_stock", "hash": HASH_A}], "post": []},
            {"pre": [], "post": []},
        )
        inv = result["clusters"]["changed"]["app.Order"]["aggregate"]["invariants"]
        assert inv == {"pre": {"removed": ["check_stock"]}}

    @pytest.mark.parametrize("category", ["pre", "post"])
    def test_an_invariant_whose_hash_differs_is_changed(self, category):
        other = "post" if category == "pre" else "pre"
        result = _invariant_diff(
            {category: [{"name": "check_stock", "hash": HASH_A}], other: []},
            {category: [{"name": "check_stock", "hash": HASH_B}], other: []},
        )
        inv = result["clusters"]["changed"]["app.Order"]["aggregate"]["invariants"]
        assert inv == {
            category: {"changed": {"check_stock": {"left": HASH_A, "right": HASH_B}}}
        }

    def test_an_invariant_with_the_same_hash_is_unchanged(self):
        invariants = {"pre": [], "post": [{"name": "check_stock", "hash": HASH_A}]}
        result = _invariant_diff(invariants, copy.deepcopy(invariants))
        assert "changed" not in result["clusters"]

    @pytest.mark.parametrize(
        "left_entry, right_entry",
        [
            ({"name": "check_stock"}, {"name": "check_stock", "hash": HASH_B}),
            ({"name": "check_stock", "hash": HASH_A}, {"name": "check_stock"}),
            ("check_stock", {"name": "check_stock", "hash": HASH_B}),
        ],
        ids=["left-no-hash", "right-no-hash", "left-name-string"],
    )
    def test_a_hash_on_one_side_only_is_no_change(self, left_entry, right_entry):
        result = _invariant_diff(
            {"pre": [], "post": [left_entry]}, {"pre": [], "post": [right_entry]}
        )
        assert "changed" not in result["clusters"]

    def test_an_ir_with_name_strings_diffs_by_name(self):
        result = _invariant_diff(
            {"pre": ["check_stock"], "post": ["total_positive"]},
            {"pre": ["check_stock"], "post": [{"name": "has_items", "hash": HASH_A}]},
        )
        inv = result["clusters"]["changed"]["app.Order"]["aggregate"]["invariants"]
        assert inv == {"post": {"added": ["has_items"], "removed": ["total_positive"]}}


class TestDiffFieldOptions:
    def _field_diff(self, left_field: dict, right_field: dict) -> dict:
        left = _minimal_ir(
            clusters={"app.Order": _make_cluster("Order", fields={"code": left_field})}
        )
        right = _minimal_ir(
            clusters={"app.Order": _make_cluster("Order", fields={"code": right_field})}
        )
        return diff_ir(left, right)

    def test_a_change_to_validator_args_changes_the_field(self):
        left_field = {
            "kind": "standard",
            "type": "String",
            "validators": [
                {"name": "app.LengthBetween", "hash": HASH_A, "args": {"low": 1}}
            ],
        }
        right_field = copy.deepcopy(left_field)
        right_field["validators"][0]["args"] = {"low": 2}
        result = self._field_diff(left_field, right_field)
        changed = result["clusters"]["changed"]["app.Order"]["aggregate"]
        assert changed["fields"]["changed"]["code"]["validators"] == {
            "left": left_field["validators"],
            "right": right_field["validators"],
        }

    def test_the_same_validators_leave_the_field_unchanged(self):
        field = {
            "kind": "standard",
            "type": "String",
            "validators": [{"name": "app.is_code", "hash": HASH_A}],
        }
        result = self._field_diff(field, copy.deepcopy(field))
        assert "changed" not in result["clusters"]


class TestDiffHandlers:
    def _make_event_handler(self, name: str, fqn: str, handlers: dict) -> dict:
        return {
            "element_type": "EVENT_HANDLER",
            "fqn": fqn,
            "handlers": handlers,
            "module": "app",
            "name": name,
            "part_of": "app.Order",
        }

    def test_added_handler_wiring(self):
        eh_left = self._make_event_handler(
            "OrderHandler", "app.OrderHandler", handlers={}
        )
        eh_right = self._make_event_handler(
            "OrderHandler",
            "app.OrderHandler",
            handlers={"Test.OrderPlaced.v1": ["on_placed"]},
        )
        left_cluster = _make_cluster(
            "Order", event_handlers={"app.OrderHandler": eh_left}
        )
        right_cluster = _make_cluster(
            "Order", event_handlers={"app.OrderHandler": eh_right}
        )
        left = _minimal_ir(clusters={"app.Order": left_cluster})
        right = _minimal_ir(clusters={"app.Order": right_cluster})
        result = diff_ir(left, right)
        eh_change = result["clusters"]["changed"]["app.Order"]["event_handlers"][
            "changed"
        ]["app.OrderHandler"]
        assert "Test.OrderPlaced.v1" in eh_change["handlers"]["added"]

    def test_removed_handler_wiring(self):
        eh_left = self._make_event_handler(
            "OrderHandler",
            "app.OrderHandler",
            handlers={"Test.OrderPlaced.v1": ["on_placed"]},
        )
        eh_right = self._make_event_handler(
            "OrderHandler", "app.OrderHandler", handlers={}
        )
        left_cluster = _make_cluster(
            "Order", event_handlers={"app.OrderHandler": eh_left}
        )
        right_cluster = _make_cluster(
            "Order", event_handlers={"app.OrderHandler": eh_right}
        )
        left = _minimal_ir(clusters={"app.Order": left_cluster})
        right = _minimal_ir(clusters={"app.Order": right_cluster})
        result = diff_ir(left, right)
        eh_change = result["clusters"]["changed"]["app.Order"]["event_handlers"][
            "changed"
        ]["app.OrderHandler"]
        assert "Test.OrderPlaced.v1" in eh_change["handlers"]["removed"]

    def test_changed_handler_methods(self):
        eh_left = self._make_event_handler(
            "OrderHandler",
            "app.OrderHandler",
            handlers={"Test.OrderPlaced.v1": ["on_placed"]},
        )
        eh_right = self._make_event_handler(
            "OrderHandler",
            "app.OrderHandler",
            handlers={"Test.OrderPlaced.v1": ["on_placed", "log_placed"]},
        )
        left_cluster = _make_cluster(
            "Order", event_handlers={"app.OrderHandler": eh_left}
        )
        right_cluster = _make_cluster(
            "Order", event_handlers={"app.OrderHandler": eh_right}
        )
        left = _minimal_ir(clusters={"app.Order": left_cluster})
        right = _minimal_ir(clusters={"app.Order": right_cluster})
        result = diff_ir(left, right)
        eh_change = result["clusters"]["changed"]["app.Order"]["event_handlers"][
            "changed"
        ]["app.OrderHandler"]
        handler_changed = eh_change["handlers"]["changed"]["Test.OrderPlaced.v1"]
        assert handler_changed["left"] == ["on_placed"]
        assert handler_changed["right"] == ["on_placed", "log_placed"]


class TestDiffApplyHandlers:
    def test_added_apply_handler(self):
        left_cluster = _make_cluster("Account")
        left_cluster["aggregate"]["apply_handlers"] = {}
        right_cluster = _make_cluster("Account")
        right_cluster["aggregate"]["apply_handlers"] = {"app.AccountOpened": "opened"}
        left = _minimal_ir(clusters={"app.Account": left_cluster})
        right = _minimal_ir(clusters={"app.Account": right_cluster})
        result = diff_ir(left, right)
        apply_diff = result["clusters"]["changed"]["app.Account"]["aggregate"][
            "apply_handlers"
        ]
        assert apply_diff["changed"]["app.AccountOpened"] == {
            "left": None,
            "right": "opened",
        }

    def test_removed_apply_handler(self):
        left_cluster = _make_cluster("Account")
        left_cluster["aggregate"]["apply_handlers"] = {"app.AccountOpened": "opened"}
        right_cluster = _make_cluster("Account")
        right_cluster["aggregate"]["apply_handlers"] = {}
        left = _minimal_ir(clusters={"app.Account": left_cluster})
        right = _minimal_ir(clusters={"app.Account": right_cluster})
        result = diff_ir(left, right)
        apply_diff = result["clusters"]["changed"]["app.Account"]["aggregate"][
            "apply_handlers"
        ]
        assert apply_diff["changed"]["app.AccountOpened"] == {
            "left": "opened",
            "right": None,
        }


class TestDiffScalarAttributes:
    def test_changed_element_name(self):
        left_event = _make_event("OrderPlaced", "app.OrderPlaced")
        right_event = _make_event("OrderPlaced", "app.OrderPlaced")
        right_event["name"] = "OrderWasPlaced"
        left = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order", events={"app.OrderPlaced": left_event}
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order", events={"app.OrderPlaced": right_event}
                )
            }
        )
        result = diff_ir(left, right)
        attrs = result["clusters"]["changed"]["app.Order"]["events"]["changed"][
            "app.OrderPlaced"
        ]["attributes"]
        assert attrs["changed"]["name"] == {
            "left": "OrderPlaced",
            "right": "OrderWasPlaced",
        }

    def test_changed_type_string(self):
        left_event = _make_event("OrderPlaced", "app.OrderPlaced")
        right_event = _make_event("OrderPlaced", "app.OrderPlaced")
        right_event["__type__"] = "Test.OrderPlaced.v2"
        left = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order", events={"app.OrderPlaced": left_event}
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order", events={"app.OrderPlaced": right_event}
                )
            }
        )
        result = diff_ir(left, right)
        attrs = result["clusters"]["changed"]["app.Order"]["events"]["changed"][
            "app.OrderPlaced"
        ]["attributes"]
        assert attrs["changed"]["__type__"]["left"] == "Test.OrderPlaced.v1"
        assert attrs["changed"]["__type__"]["right"] == "Test.OrderPlaced.v2"


class TestDiffProjectionSubsections:
    def _make_projection_group(
        self, name: str, projectors: dict | None = None, queries: dict | None = None
    ) -> dict:
        return {
            "projection": {
                "element_type": "PROJECTION",
                "fields": {},
                "fqn": f"app.{name}",
                "module": "app",
                "name": name,
            },
            "projectors": projectors or {},
            "queries": queries or {},
            "query_handlers": {},
        }

    def test_added_projector(self):
        projector = {
            "element_type": "PROJECTOR",
            "fqn": "app.DashProjector",
            "handlers": {},
            "module": "app",
            "name": "DashProjector",
        }
        left = _minimal_ir(
            projections={"app.Dashboard": self._make_projection_group("Dashboard")}
        )
        right = _minimal_ir(
            projections={
                "app.Dashboard": self._make_projection_group(
                    "Dashboard", projectors={"app.DashProjector": projector}
                )
            }
        )
        result = diff_ir(left, right)
        proj_change = result["projections"]["changed"]["app.Dashboard"]
        assert "app.DashProjector" in proj_change["projectors"]["added"]

    def test_added_query(self):
        query = {
            "element_type": "QUERY",
            "fields": {"order_id": {"kind": "standard", "type": "String"}},
            "fqn": "app.GetDashboard",
            "module": "app",
            "name": "GetDashboard",
        }
        left = _minimal_ir(
            projections={"app.Dashboard": self._make_projection_group("Dashboard")}
        )
        right = _minimal_ir(
            projections={
                "app.Dashboard": self._make_projection_group(
                    "Dashboard", queries={"app.GetDashboard": query}
                )
            }
        )
        result = diff_ir(left, right)
        proj_change = result["projections"]["changed"]["app.Dashboard"]
        assert "app.GetDashboard" in proj_change["queries"]["added"]


class TestDiffDiagnostics:
    def test_added_diagnostic(self):
        left = _minimal_ir()
        right = _minimal_ir(
            diagnostics=[
                {
                    "code": "UNHANDLED_EVENT",
                    "element": "app.OrderPlaced",
                    "level": "warning",
                    "message": "No handler",
                }
            ]
        )
        result = diff_ir(left, right)
        assert len(result["diagnostics"]["added"]) == 1

    def test_resolved_diagnostic(self):
        left = _minimal_ir(
            diagnostics=[
                {
                    "code": "UNUSED_COMMAND",
                    "element": "app.PlaceOrder",
                    "level": "warning",
                    "message": "No handler",
                }
            ]
        )
        right = _minimal_ir()
        result = diff_ir(left, right)
        assert len(result["diagnostics"]["resolved"]) == 1

    def test_unchanged_diagnostic_not_listed(self):
        diag = [
            {
                "code": "UNHANDLED_EVENT",
                "element": "app.OrderPlaced",
                "level": "warning",
                "message": "No handler",
            }
        ]
        left = _minimal_ir(diagnostics=copy.deepcopy(diag))
        right = _minimal_ir(diagnostics=copy.deepcopy(diag))
        result = diff_ir(left, right)
        assert result.get("diagnostics", {}) == {}


class TestDiffDomain:
    def test_changed_domain_config(self):
        left = _minimal_ir()
        right = _minimal_ir()
        right["domain"]["event_processing"] = "async"
        result = diff_ir(left, right)
        changed = result["domain"]["changed"]
        assert changed["event_processing"] == {"left": "sync", "right": "async"}

    def test_changed_domain_name(self):
        left = _minimal_ir()
        right = _minimal_ir()
        right["domain"]["name"] = "NewName"
        result = diff_ir(left, right)
        assert "name" in result["domain"]["changed"]


class TestDiffProjections:
    def _make_projection_group(self, name: str, fields: dict | None = None) -> dict:
        return {
            "projection": {
                "element_type": "PROJECTION",
                "fields": fields or {},
                "fqn": f"app.{name}",
                "module": "app",
                "name": name,
            },
            "projectors": {},
            "queries": {},
            "query_handlers": {},
        }

    def test_added_projection(self):
        left = _minimal_ir()
        right = _minimal_ir(
            projections={"app.Dashboard": self._make_projection_group("Dashboard")}
        )
        result = diff_ir(left, right)
        assert "app.Dashboard" in result["projections"]["added"]

    def test_removed_projection(self):
        left = _minimal_ir(
            projections={"app.Dashboard": self._make_projection_group("Dashboard")}
        )
        right = _minimal_ir()
        result = diff_ir(left, right)
        assert "app.Dashboard" in result["projections"]["removed"]

    def test_changed_projection_field(self):
        left_proj = self._make_projection_group(
            "Dashboard", fields={"total": {"kind": "standard", "type": "Float"}}
        )
        right_proj = self._make_projection_group(
            "Dashboard", fields={"total": {"kind": "standard", "type": "Integer"}}
        )
        left = _minimal_ir(projections={"app.Dashboard": left_proj})
        right = _minimal_ir(projections={"app.Dashboard": right_proj})
        result = diff_ir(left, right)
        proj_change = result["projections"]["changed"]["app.Dashboard"]["projection"][
            "fields"
        ]
        assert proj_change["changed"]["total"]["type"] == {
            "left": "Float",
            "right": "Integer",
        }


class TestDiffFlows:
    def test_added_subscriber(self):
        left = _minimal_ir()
        right = _minimal_ir(
            flows={
                "domain_services": {},
                "process_managers": {},
                "subscribers": {
                    "app.PaymentSub": {
                        "element_type": "SUBSCRIBER",
                        "fqn": "app.PaymentSub",
                        "module": "app",
                        "name": "PaymentSub",
                        "broker": "default",
                        "stream": "payments",
                    }
                },
            }
        )
        result = diff_ir(left, right)
        assert "app.PaymentSub" in result["flows"]["subscribers"]["added"]

    def test_removed_process_manager(self):
        left = _minimal_ir(
            flows={
                "domain_services": {},
                "process_managers": {
                    "app.Fulfillment": {
                        "element_type": "PROCESS_MANAGER",
                        "fqn": "app.Fulfillment",
                        "module": "app",
                        "name": "Fulfillment",
                    }
                },
                "subscribers": {},
            }
        )
        right = _minimal_ir()
        result = diff_ir(left, right)
        assert "app.Fulfillment" in result["flows"]["process_managers"]["removed"]


class TestDiffSummary:
    def test_checksums_in_summary(self):
        left = _minimal_ir(checksum="sha256:left111")
        right = _minimal_ir(checksum="sha256:right222")
        result = diff_ir(left, right)
        assert result["summary"]["left_checksum"] == "sha256:left111"
        assert result["summary"]["right_checksum"] == "sha256:right222"

    def test_has_changes_true_when_clusters_differ(self):
        left = _minimal_ir()
        right = _minimal_ir(clusters={"app.Order": _make_cluster("Order")})
        result = diff_ir(left, right)
        assert result["summary"]["has_changes"] is True

    def test_has_changes_true_when_only_diagnostics_differ(self):
        left = _minimal_ir()
        right = _minimal_ir(
            diagnostics=[
                {
                    "code": "UNHANDLED_EVENT",
                    "element": "app.X",
                    "level": "warning",
                    "message": "msg",
                }
            ]
        )
        result = diff_ir(left, right)
        assert result["summary"]["has_changes"] is True


@pytest.mark.no_test_domain
class TestDiffWithRealDomains:
    def test_diff_same_domain_is_empty(self):
        from protean.ir.builder import IRBuilder

        from .elements import build_cluster_test_domain

        domain = build_cluster_test_domain()
        ir = IRBuilder(domain).build()
        result = diff_ir(ir, copy.deepcopy(ir))
        assert result["summary"]["has_changes"] is False

    def test_diff_different_domains_has_changes(self):
        from protean.ir.builder import IRBuilder

        from .elements import build_cluster_test_domain, build_handler_test_domain

        ir1 = IRBuilder(build_cluster_test_domain()).build()
        ir2 = IRBuilder(build_handler_test_domain()).build()
        result = diff_ir(ir1, ir2)
        assert result["summary"]["has_changes"] is True
        # The two domains define different aggregates.
        assert result["clusters"]


class TestDiffMethodEdges:
    def test_changed_raises_reported_once_under_the_element(self):
        left_cluster = _make_cluster("Order")
        left_cluster["aggregate"]["method_edges"] = {
            "place": {"raises": ["app.OrderPlaced"]}
        }
        right_cluster = _make_cluster("Order")
        right_cluster["aggregate"]["method_edges"] = {
            "place": {"raises": ["app.OrderPlaced", "app.OrderShipped"]}
        }
        left = _minimal_ir(clusters={"app.Order": left_cluster})
        right = _minimal_ir(clusters={"app.Order": right_cluster})

        result = diff_ir(left, right)

        agg_delta = result["clusters"]["changed"]["app.Order"]["aggregate"]
        change = agg_delta["method_edges"]["changed"]["place"]
        assert change == {
            "left": {"raises": ["app.OrderPlaced"]},
            "right": {"raises": ["app.OrderPlaced", "app.OrderShipped"]},
        }
        assert "attributes" not in agg_delta

    def test_added_and_removed_method_edges(self):
        left_cluster = _make_cluster("Order")
        left_cluster["aggregate"]["method_edges"] = {
            "gone": {"raises": ["app.OrderPlaced"]}
        }
        right_cluster = _make_cluster("Order")
        right_cluster["aggregate"]["method_edges"] = {
            "fresh": {"raises": ["app.OrderShipped"]}
        }
        left = _minimal_ir(clusters={"app.Order": left_cluster})
        right = _minimal_ir(clusters={"app.Order": right_cluster})

        result = diff_ir(left, right)

        agg_delta = result["clusters"]["changed"]["app.Order"]["aggregate"]
        edges = agg_delta["method_edges"]
        assert edges["added"] == {"fresh": {"raises": ["app.OrderShipped"]}}
        assert edges["removed"] == {"gone": {"raises": ["app.OrderPlaced"]}}
        assert "attributes" not in agg_delta

    def test_unchanged_method_is_left_out_of_the_delta(self):
        # Leaving out unchanged methods keeps a one-method change on a
        # multi-method element readable.
        left_cluster = _make_cluster("Order")
        left_cluster["aggregate"]["method_edges"] = {
            "place": {"raises": ["app.OrderPlaced"]},
            "ship": {"raises": ["app.OrderShipped"]},
        }
        right_cluster = _make_cluster("Order")
        right_cluster["aggregate"]["method_edges"] = {
            "place": {"raises": ["app.OrderPlaced"]},
            "ship": {"raises": ["app.OrderShipped", "app.OrderDelivered"]},
        }
        left = _minimal_ir(clusters={"app.Order": left_cluster})
        right = _minimal_ir(clusters={"app.Order": right_cluster})

        result = diff_ir(left, right)

        edges = result["clusters"]["changed"]["app.Order"]["aggregate"]["method_edges"]
        assert set(edges["changed"]) == {"ship"}
        assert "added" not in edges
        assert "removed" not in edges

    def test_changed_invokes_on_a_handler_reported_once(self):
        # A command handler is a non-aggregate element with an invoke-shaped
        # edge. ``_diff_element`` serves every subsection, so the handler's
        # changed ``invokes`` edge diffs the same way as an aggregate's.
        def _handler(invokes):
            return {
                "element_type": "COMMAND_HANDLER",
                "fqn": "app.OrderCommandHandler",
                "module": "app",
                "name": "OrderCommandHandler",
                "part_of": "app.Order",
                "handlers": {},
                "method_edges": {"handle_place": {"invokes": invokes}},
            }

        left_cluster = _make_cluster(
            "Order",
            command_handlers={
                "app.OrderCommandHandler": _handler(
                    [{"element": "app.Order", "method": "place"}]
                )
            },
        )
        right_cluster = _make_cluster(
            "Order",
            command_handlers={
                "app.OrderCommandHandler": _handler(
                    [
                        {"element": "app.Order", "method": "place"},
                        {"element": "app.OrderLine", "method": "adjust"},
                    ]
                )
            },
        )
        left = _minimal_ir(clusters={"app.Order": left_cluster})
        right = _minimal_ir(clusters={"app.Order": right_cluster})

        result = diff_ir(left, right)

        handler_delta = result["clusters"]["changed"]["app.Order"]["command_handlers"][
            "changed"
        ]["app.OrderCommandHandler"]
        change = handler_delta["method_edges"]["changed"]["handle_place"]
        assert change["left"] == {
            "invokes": [{"element": "app.Order", "method": "place"}]
        }
        assert change["right"]["invokes"][-1] == {
            "element": "app.OrderLine",
            "method": "adjust",
        }
        assert "attributes" not in handler_delta


@pytest.mark.no_test_domain
class TestDiffSharedTypes:
    def test_a_changed_option_shows_on_the_type_and_on_each_field(self):
        left = shared.order_ir(shared.OrderId)
        name = shared.fqn(shared.OrderId)
        right = copy.deepcopy(left)
        right["shared_types"][name]["max_length"] = 10

        result = diff_ir(left, right)

        moved = {"max_length": {"left": 8, "right": 10}}
        assert result["shared_types"] == {"changed": {name: {"changed": moved}}}
        (cluster,) = result["clusters"]["changed"].values()
        assert cluster["aggregate"]["fields"]["changed"]["value"] == moved
        assert result["summary"]["counts"]["changed"] == 2

    def test_an_added_and_a_removed_type_are_listed_and_counted(self):
        entry = {"name": "Email", "targets": [], "type": "String"}
        without = _minimal_ir()
        with_type = _minimal_ir(shared_types={"app.Email": entry})

        added = diff_ir(without, with_type)
        assert added["shared_types"] == {"added": {"app.Email": {"name": "Email"}}}
        assert added["summary"]["counts"]["added"] == 1

        removed = diff_ir(with_type, without)
        assert removed["shared_types"] == {"removed": {"app.Email": {"name": "Email"}}}
        assert removed["summary"]["counts"]["removed"] == 1

    def test_equal_sections_report_no_change(self):
        ir = shared.order_ir(shared.OrderId)
        result = diff_ir(ir, copy.deepcopy(ir))
        assert result["shared_types"] == {}
        assert result["summary"]["has_changes"] is False

    def test_a_field_that_moves_to_an_equal_shared_type_changes_one_key(self):
        left = shared.order_ir(str, lambda: field(max_length=8))
        right = shared.order_ir(shared.OrderId)
        (cluster,) = diff_ir(left, right)["clusters"]["changed"].values()
        assert cluster["aggregate"]["fields"]["changed"]["value"] == {
            "shared_type": {"left": None, "right": shared.fqn(shared.OrderId)}
        }

    def test_a_validator_of_the_shared_type_is_compared_once(self):
        left = shared.order_ir(shared.CheckedEmail)
        right = copy.deepcopy(left)
        shared.value_field(right)["validators"] = [{"name": "app.extra"}]
        (cluster,) = diff_ir(left, right)["clusters"]["changed"].values()
        change = cluster["aggregate"]["fields"]["changed"]["value"]["validators"]
        assert len(change["left"]) == 1
        assert [item["name"] for item in change["right"]] == [
            f"{shared.__name__}.has_no_spaces",
            "app.extra",
        ]
