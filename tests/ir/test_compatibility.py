from __future__ import annotations

import copy
from enum import Enum

import pytest

from protean import Aggregate, DatabaseModel, Entity, ValueObject, invariant
from protean.exceptions import ConfigurationError
from protean.fields import auto, computed, field
from protean.ir.diff import (
    CompatibilityChange,
    CompatibilityReport,
    classify_changes,
    diff_ir,
)
from protean.utils.upcasting import missing_upcaster_source_versions
from tests.ir.support import shared_types as shared
from tests.ir.support.type_namespace import field_namespace

# These helpers follow the conventions of test_diff.py.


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
    entities: dict | None = None,
    value_objects: dict | None = None,
    database_models: dict | None = None,
    options: dict | None = None,
) -> dict:
    return {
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
        "database_models": database_models or {},
        "entities": entities or {},
        "event_handlers": {},
        "events": events or {},
        "repositories": {},
        "value_objects": value_objects or {},
    }


def _make_event(
    name: str, fqn: str, fields: dict | None = None, **extra: object
) -> dict:
    entry: dict = {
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
    entry.update(extra)
    return entry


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


def _make_entity(name: str, fqn: str, fields: dict | None = None) -> dict:
    return {
        "element_type": "ENTITY",
        "fields": fields or {},
        "fqn": fqn,
        "module": "app",
        "name": name,
        "part_of": "app.Order",
    }


def _make_projection_group(
    name: str,
    fields: dict | None = None,
    projectors: dict | None = None,
    database_models: dict | None = None,
) -> dict:
    return {
        "database_models": database_models or {},
        "projection": {
            "element_type": "PROJECTION",
            "fields": fields or {},
            "fqn": f"app.{name}",
            "module": "app",
            "name": name,
        },
        "projectors": projectors or {},
        "queries": {},
        "query_handlers": {},
    }


def _run(
    left: dict, right: dict, current_version: str | None = None
) -> CompatibilityReport:
    diff = diff_ir(left, right, current_version=current_version)
    return classify_changes(diff, left, right, current_version=current_version)


class TestCompatibilityReportDataclass:
    def test_empty_report_is_not_breaking(self):
        report = CompatibilityReport()
        assert report.is_breaking is False

    def test_report_with_breaking_changes_is_breaking(self):
        report = CompatibilityReport()
        report.breaking_changes.append(
            CompatibilityChange(
                severity="breaking",
                element_fqn="app.Order",
                change_type="element_removed",
                message="AGGREGATE 'app.Order' was removed",
            )
        )
        assert report.is_breaking is True

    def test_report_with_only_safe_changes_is_not_breaking(self):
        report = CompatibilityReport()
        report.safe_changes.append(
            CompatibilityChange(
                severity="safe",
                element_fqn="app.Order",
                change_type="element_added",
                message="AGGREGATE 'app.Order' was added",
            )
        )
        assert report.is_breaking is False

    def test_change_fields(self):
        change = CompatibilityChange(
            severity="breaking",
            element_fqn="app.Order",
            change_type="field_removed",
            message="Field 'name' removed from AGGREGATE 'app.Order'",
        )
        assert change.severity == "breaking"
        assert change.element_fqn == "app.Order"
        assert change.change_type == "field_removed"
        assert "name" in change.message


class TestClassifyIdentical:
    def test_no_changes(self):
        ir = _minimal_ir()
        report = _run(ir, copy.deepcopy(ir))
        assert report.breaking_changes == []
        assert report.safe_changes == []
        assert report.is_breaking is False

    def test_identical_with_cluster(self):
        ir = _minimal_ir(clusters={"app.Order": _make_cluster("Order")})
        report = _run(ir, copy.deepcopy(ir))
        assert report.breaking_changes == []
        assert report.safe_changes == []


class TestClassifyClusterAddedRemoved:
    def test_added_cluster_is_safe(self):
        left = _minimal_ir()
        right = _minimal_ir(clusters={"app.Order": _make_cluster("Order")})
        report = _run(left, right)
        assert report.is_breaking is False
        assert len(report.safe_changes) == 1
        change = report.safe_changes[0]
        assert change.change_type == "element_added"
        assert change.element_fqn == "app.Order"
        assert change.severity == "safe"

    def test_removed_cluster_is_breaking(self):
        left = _minimal_ir(clusters={"app.Order": _make_cluster("Order")})
        right = _minimal_ir()
        report = _run(left, right)
        assert report.is_breaking is True
        assert len(report.breaking_changes) == 1
        change = report.breaking_changes[0]
        assert change.change_type == "element_removed"
        assert change.element_fqn == "app.Order"
        assert change.severity == "breaking"

    def test_added_and_removed_clusters(self):
        left = _minimal_ir(clusters={"app.Order": _make_cluster("Order")})
        right = _minimal_ir(clusters={"app.Product": _make_cluster("Product")})
        report = _run(left, right)
        assert report.is_breaking is True
        breaking_fqns = {c.element_fqn for c in report.breaking_changes}
        safe_fqns = {c.element_fqn for c in report.safe_changes}
        assert "app.Order" in breaking_fqns
        assert "app.Product" in safe_fqns

    def test_added_and_removed_cluster_messages_name_the_aggregate(self):
        left = _minimal_ir(clusters={"app.Order": _make_cluster("Order")})
        right = _minimal_ir(clusters={"app.Product": _make_cluster("Product")})
        report = _run(left, right)
        assert [c.message for c in report.safe_changes] == [
            "AGGREGATE 'app.Product' was added"
        ]
        assert [c.message for c in report.breaking_changes] == [
            "AGGREGATE 'app.Order' was removed"
        ]

    def test_added_and_removed_cluster_element_messages_name_the_element_type(self):
        cancel = _make_command("CancelOrder", "app.CancelOrder")
        place = _make_command("PlaceOrder", "app.PlaceOrder")
        left = _minimal_ir(
            clusters={
                "app.Order": _make_cluster("Order", commands={"app.PlaceOrder": place})
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order", commands={"app.CancelOrder": cancel}
                )
            }
        )
        report = _run(left, right)
        assert [c.message for c in report.safe_changes] == [
            "COMMAND 'app.CancelOrder' was added"
        ]
        assert [c.message for c in report.breaking_changes] == [
            "COMMAND 'app.PlaceOrder' was removed"
        ]


class TestClassifyAggregateFieldChanges:
    def test_added_optional_field_is_safe(self):
        left = _minimal_ir(clusters={"app.Order": _make_cluster("Order", fields={})})
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    fields={"note": {"kind": "standard", "type": "String"}},
                )
            }
        )
        report = _run(left, right)
        assert report.is_breaking is False
        assert len(report.safe_changes) == 1
        change = report.safe_changes[0]
        assert change.change_type == "optional_field_added"
        assert "note" in change.message

    def test_added_required_field_without_default_is_breaking(self):
        left = _minimal_ir(clusters={"app.Order": _make_cluster("Order", fields={})})
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    fields={
                        "amount": {
                            "kind": "standard",
                            "type": "Float",
                            "required": True,
                        }
                    },
                )
            }
        )
        report = _run(left, right)
        assert report.is_breaking is True
        change = report.breaking_changes[0]
        assert change.change_type == "required_field_added"
        assert "amount" in change.message

    def test_added_required_field_with_default_is_safe(self):
        left = _minimal_ir(clusters={"app.Order": _make_cluster("Order", fields={})})
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    fields={
                        "status": {
                            "kind": "standard",
                            "type": "String",
                            "required": True,
                            "default": "pending",
                        }
                    },
                )
            }
        )
        report = _run(left, right)
        assert report.is_breaking is False
        change = report.safe_changes[0]
        assert change.change_type == "required_field_with_default_added"
        assert "with a default" in change.message

    def test_removed_field_is_breaking(self):
        left = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    fields={
                        "name": {"kind": "standard", "type": "String"},
                        "legacy": {"kind": "standard", "type": "String"},
                    },
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order", fields={"name": {"kind": "standard", "type": "String"}}
                )
            }
        )
        report = _run(left, right)
        assert report.is_breaking is True
        change = report.breaking_changes[0]
        assert change.change_type == "field_removed"
        assert "legacy" in change.message

    def test_field_type_change_is_breaking(self):
        left = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    fields={"amount": {"kind": "standard", "type": "Float"}},
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    fields={"amount": {"kind": "standard", "type": "Integer"}},
                )
            }
        )
        report = _run(left, right)
        assert report.is_breaking is True
        change = report.breaking_changes[0]
        assert change.change_type == "field_type_changed"
        assert "amount" in change.message
        assert "Float" in change.message
        assert "Integer" in change.message

    def test_a_raised_max_length_gives_one_safe_entry(self):
        report = _run(
            _with_order({"name": _std(max_length=100)}),
            _with_order({"name": _std(max_length=200)}),
        )
        assert report.breaking_changes == []
        assert [(c.change_type, c.field_name) for c in report.safe_changes] == [
            ("field_check_loosened", "name")
        ]
        assert report.safe_changes[0].message == (
            "Field 'name' changes max_length from 100 to 200 in AGGREGATE 'app.Order'"
        )

    def test_a_lowered_max_length_gives_one_breaking_entry(self):
        report = _run(
            _with_order({"name": _std(max_length=100)}),
            _with_order({"name": _std(max_length=50)}),
        )
        assert report.safe_changes == []
        assert [(c.change_type, c.field_name) for c in report.breaking_changes] == [
            ("field_check_tightened", "name")
        ]
        assert report.breaking_changes[0].message == (
            "Field 'name' changes max_length from 100 to 50 in AGGREGATE 'app.Order'. "
            "Stored data that breaks the new rule needs a data migration"
        )


def _std(type_name: str = "String", **extra: object) -> dict:
    return {"kind": "standard", "type": type_name, **extra}


def _with_order(fields: dict, options: dict | None = None, **ir: object) -> dict:
    """Return an IR whose only aggregate is ``app.Order`` with *fields*."""
    cluster = _make_cluster("Order", fields=fields, options=options)
    return _minimal_ir(clusters={"app.Order": cluster}, **ir)


def _with_event(fields: dict, **ir: object) -> dict:
    """Return an IR whose only event is ``app.OrderPlaced`` with *fields*."""
    event = _make_event("OrderPlaced", "app.OrderPlaced", fields=fields)
    cluster = _make_cluster("Order", events={"app.OrderPlaced": event})
    return _minimal_ir(clusters={"app.Order": cluster}, **ir)


class TestClassifyFieldRename:
    def test_declared_rename_is_safe_not_remove_add(self):
        report = _run(
            _with_event({"name": _std()}),
            _with_event({"customer_name": _std(renamed_from=["name"])}),
        )

        assert report.is_breaking is False
        assert [c.change_type for c in report.safe_changes] == ["field_renamed"]
        assert "name" in report.safe_changes[0].message
        assert "customer_name" in report.safe_changes[0].message
        # The diff holds a remove and add pair. The classifier folds the pair into
        # one field_renamed.
        assert report.breaking_changes == []

    def test_required_field_rename_is_still_safe(self):
        """The alias resolves old payloads, so a rename to a required field is not a 'required field added without default'."""
        report = _run(
            _with_event({"name": _std()}),
            _with_event({"customer_name": _std(required=True, renamed_from=["name"])}),
        )
        assert report.is_breaking is False
        assert [c.change_type for c in report.safe_changes] == ["field_renamed"]

    def test_rename_without_matching_alias_is_still_breaking(self):
        report = _run(
            _with_event({"name": _std()}), _with_event({"customer_name": _std()})
        )
        assert report.is_breaking is True
        assert "field_removed" in {c.change_type for c in report.breaking_changes}
        assert "field_renamed" not in {c.change_type for c in report.safe_changes}

    def test_alias_naming_a_still_present_field_is_not_a_rename(self):
        """renamed_from must name a removed field, so an alias of a field that still exists makes a plain addition."""
        report = _run(
            _with_event({"name": _std()}),
            _with_event({"name": _std(), "customer_name": _std(renamed_from=["name"])}),
        )
        assert "field_renamed" not in {c.change_type for c in report.safe_changes}
        assert "optional_field_added" in {c.change_type for c in report.safe_changes}

    def test_multiple_aliases_one_matches_removed_field(self):
        report = _run(
            _with_event({"name": _std()}),
            _with_event({"customer_name": _std(renamed_from=["ancient", "name"])}),
        )
        assert report.is_breaking is False
        assert [c.change_type for c in report.safe_changes] == ["field_renamed"]

    def test_renamed_field_on_an_event_sourced_aggregate_is_safe(self):
        """An event-sourced aggregate saves events, so no stored name applies."""
        report = _run(
            _with_order({"name": _std()}, _es_options(), ir_version="0.5.0"),
            _with_order(
                {"customer_name": _std(renamed_from=["name"])},
                _es_options(),
                ir_version="0.5.0",
            ),
        )
        assert report.breaking_changes == []
        assert [c.change_type for c in report.safe_changes] == ["field_renamed"]

    def test_renamed_field_on_an_aggregate_whose_model_keeps_the_name_is_safe(self):
        left = _with_order({"name": _std()}, ir_version="0.5.0")
        right = _with_order(
            {"customer_name": _std(renamed_from=["name"])}, ir_version="0.5.0"
        )
        right["clusters"]["app.Order"]["database_models"] = {
            "app.OrderModel": {
                "element": "app.Order",
                "element_type": "DATABASE_MODEL",
                "fields": {},
                "fqn": "app.OrderModel",
                "name": "OrderModel",
                "part_of": "app.Order",
                "stored_names": {"customer_name": "name"},
            }
        }
        report = _run(left, right)
        assert report.breaking_changes == []
        assert sorted(c.change_type for c in report.safe_changes) == [
            "element_added",
            "field_renamed",
        ]
        assert any(
            "its stored name is unchanged" in c.message for c in report.safe_changes
        )

    def test_rename_with_type_change_is_breaking(self):
        """An old payload's value cannot satisfy the new type, so a rename that also changes the type is breaking."""
        report = _run(
            _with_event({"amount": _std("Integer")}),
            _with_event({"total": _std("Float", renamed_from=["amount"])}),
        )
        assert report.is_breaking is True
        change = report.breaking_changes[0]
        assert change.change_type == "field_type_changed"
        assert "amount" in change.message and "total" in change.message
        assert "Integer" in change.message and "Float" in change.message
        assert "field_renamed" not in {c.change_type for c in report.safe_changes}

    def test_rename_that_drops_none_is_breaking(self):
        report = _run(
            _with_event({"name": _std(nullable=True)}),
            _with_event({"customer_name": _std(renamed_from=["name"])}),
        )
        assert report.safe_changes == []
        assert [(c.change_type, c.field_name) for c in report.breaking_changes] == [
            ("field_made_non_nullable", "name")
        ]
        assert "customer_name" in report.breaking_changes[0].message

    def test_rename_that_adds_none_is_safe(self):
        report = _run(
            _with_event({"name": _std()}),
            _with_event({"customer_name": _std(nullable=True, renamed_from=["name"])}),
        )
        assert report.breaking_changes == []
        assert [c.change_type for c in report.safe_changes] == [
            "field_renamed",
            "field_made_nullable",
        ]


class TestClassifyNullability:
    """A field that starts or stops accepting ``None``."""

    def test_an_added_none_is_safe_and_breaks_old_readers(self):
        report = _run(
            _with_order({"note": _std()}), _with_order({"note": _std(nullable=True)})
        )
        assert report.is_breaking is False
        (change,) = report.safe_changes
        assert (change.change_type, change.field_name, change.forward_safe) == (
            "field_made_nullable",
            "note",
            False,
        )
        assert report.avro_verdict == "BACKWARD"

    def test_a_dropped_none_is_breaking(self):
        report = _run(
            _with_order({"note": _std(nullable=True)}), _with_order({"note": _std()})
        )
        assert report.safe_changes == []
        (change,) = report.breaking_changes
        assert (change.change_type, change.field_name) == (
            "field_made_non_nullable",
            "note",
        )
        assert change.message == (
            "Field 'note' no longer accepts None in AGGREGATE 'app.Order'"
        )

    def test_a_field_that_becomes_computed_keeps_its_nullable_column(self):
        report = _run(
            _with_order({"note": _std(nullable=True)}),
            _with_order({"note": _std(computed=True)}),
        )
        assert report.breaking_changes == []

    @pytest.mark.parametrize("nullable_side", ["left", "right"])
    def test_a_computed_field_gets_no_nullability_entry(self, nullable_side):
        plain, nullable = _std(computed=True), _std(computed=True, nullable=True)
        left, right = (
            (nullable, plain) if nullable_side == "left" else (plain, nullable)
        )
        report = _run(_with_order({"note": left}), _with_order({"note": right}))
        assert report.breaking_changes == []
        assert report.safe_changes == []

    def test_a_dropped_none_on_the_items_is_breaking(self):
        left = {"kind": "list", "content_type": "String", "content_nullable": True}
        right = {"kind": "list", "content_type": "String"}
        report = _run(_with_order({"tags": left}), _with_order({"tags": right}))
        (change,) = report.breaking_changes
        assert change.change_type == "field_made_non_nullable"
        assert "no longer accepts None as an item" in change.message

        widened = _run(_with_order({"tags": right}), _with_order({"tags": left}))
        assert widened.breaking_changes == []
        assert [c.change_type for c in widened.safe_changes] == ["field_made_nullable"]

    def test_a_dropped_none_wins_over_an_added_one(self):
        left = {"kind": "list", "content_type": "String", "content_nullable": True}
        right = {"kind": "list", "content_type": "String", "nullable": True}
        report = _run(_with_order({"tags": left}), _with_order({"tags": right}))
        assert [c.change_type for c in report.breaking_changes] == [
            "field_made_non_nullable"
        ]
        assert report.safe_changes == []

    @pytest.mark.parametrize(
        ("left", "right"),
        [
            (_std("String", nullable=True), _std("Integer")),
            (_std("String"), _std("Integer", nullable=True)),
            (
                _std("Decimal", precision=10, scale=2, nullable=True),
                _std("Decimal", precision=10, scale=4),
            ),
        ],
    )
    def test_a_type_or_decimal_change_wins(self, left, right):
        report = _run(_with_order({"amount": left}), _with_order({"amount": right}))
        assert [c.change_type for c in report.breaking_changes] == [
            "field_type_changed"
        ]
        assert report.safe_changes == []

    def test_a_widened_decimal_hides_a_dropped_none(self):
        report = _run(
            _with_order(
                {"amount": _std("Decimal", precision=10, scale=2, nullable=True)}
            ),
            _with_order({"amount": _std("Decimal", precision=12, scale=2)}),
        )
        assert report.breaking_changes == []
        assert [c.change_type for c in report.safe_changes] == [
            "field_precision_widened"
        ]

    @pytest.mark.parametrize("section", ["value_objects", "commands"])
    def test_other_elements_follow_the_same_rule(self, section):
        def build(field: dict) -> dict:
            entry = _make_command("Thing", "app.Thing", fields={"note": field})
            cluster = _make_cluster("Order", **{section: {"app.Thing": entry}})
            return _minimal_ir(clusters={"app.Order": cluster})

        narrowed = _run(build(_std(nullable=True)), build(_std()))
        assert [(c.change_type, c.element_fqn) for c in narrowed.breaking_changes] == [
            ("field_made_non_nullable", "app.Thing")
        ]
        assert narrowed.avro_verdict == "FORWARD"

        widened = _run(build(_std()), build(_std(nullable=True)))
        assert widened.breaking_changes == []
        assert widened.avro_verdict == "BACKWARD"

    def test_an_upcaster_covers_a_dropped_none(self):
        left = _with_event({"note": _std(nullable=True)})
        right = _with_event(
            {"note": _std()},
            upcasters={"OrderPlaced": [{"from_version": 1, "to_version": 2}]},
        )
        event = right["clusters"]["app.Order"]["events"]["app.OrderPlaced"]
        event["__version__"] = 2
        event["__type__"] = "Test.OrderPlaced.v2"
        report = _run(left, right)
        mitigated = [
            c for c in report.safe_changes if c.change_type == "field_made_non_nullable"
        ]
        assert [c.mitigated_by for c in mitigated] == ["upcaster OrderPlaced v1->v2"]
        assert report.is_breaking is False


class TestClassifyAcrossIRVersions:
    """A baseline from before 0.5.0 records other types and no ``nullable``."""

    @staticmethod
    def _report(
        left: dict,
        right: dict,
        identity_type: str | None = "string",
        versions: tuple[object, str] = ("0.4.0", "0.5.0"),
    ) -> CompatibilityReport:
        old = _with_order({"field": left}, ir_version=versions[0])
        old["domain"]["identity_type"] = identity_type
        return _run(old, _with_order({"field": right}, ir_version=versions[1]))

    @pytest.mark.parametrize(
        ("left", "right", "identity_type"),
        [
            ({"kind": "text", "type": "Text"}, "String", "string"),
            ({"kind": "status", "type": "Status"}, "String", "string"),
            ({"kind": "identifier", "type": "Identifier"}, "String", "string"),
            ({"kind": "identifier", "type": "Identifier"}, "String", "integer"),
        ],
    )
    def test_a_type_stored_the_same_way_records_nothing(
        self, left, right, identity_type
    ):
        report = self._report(
            {**left, "required": True}, _std(right, required=True), identity_type
        )
        assert report.breaking_changes == []
        assert report.safe_changes == []

    @pytest.mark.parametrize(
        ("identity_type", "stored"),
        [
            ("string", "String"),
            (None, "String"),
            ("integer", "Integer"),
            ("uuid", "UUID"),
        ],
    )
    def test_an_identity_maps_by_the_identity_type(self, identity_type, stored):
        left = {"kind": "identifier", "type": "Identifier", "identifier": True}
        report = self._report(left, _std(stored, identifier=True), identity_type)
        assert report.breaking_changes == []
        assert report.safe_changes == []

    def test_an_integer_identity_declared_as_str_is_breaking(self):
        left = {"kind": "identifier", "type": "Identifier", "identifier": True}
        report = self._report(left, _std(identifier=True), "integer")
        (change,) = report.breaking_changes
        assert change.change_type == "field_type_changed"
        assert "Integer" in change.message and "String" in change.message

    @pytest.mark.parametrize("text_on_the_left", [True, False])
    def test_two_older_irs_compare_the_recorded_types(self, text_on_the_left):
        sides = [{"kind": "text", "type": "Text"}, _std()]
        if not text_on_the_left:
            sides.reverse()
        report = self._report(*sides, versions=("0.4.0", "0.4.0"))
        assert [c.change_type for c in report.breaking_changes] == [
            "field_type_changed"
        ]

    def test_a_string_identity_keeps_its_type_in_an_integer_domain(self):
        report = self._report(_std(identifier=True), _std(identifier=True), "integer")
        assert report.breaking_changes == []
        assert report.safe_changes == []

    @pytest.mark.parametrize("kind", ["standard", "value_object_list"])
    def test_a_required_field_that_accepts_none_reads_as_made_nullable(self, kind):
        """The older entry of a required ``str | None`` equals that of ``str``."""
        entry = {"kind": kind, "type": "String", "required": True}
        report = self._report(entry, {**entry, "nullable": True})
        assert report.breaking_changes == []
        assert [c.change_type for c in report.safe_changes] == ["field_made_nullable"]

    def test_equal_entries_of_a_projection_that_drop_none_are_breaking(self):
        def build(ir_version: str) -> dict:
            group = {"projection": {"fields": {"note": _std()}, "options": {}}}
            return _minimal_ir(
                projections={"app.Summary": group}, ir_version=ir_version
            )

        left, right = build("0.4.0"), build("0.5.0")
        diff = diff_ir(left, right)
        assert diff["summary"]["has_changes"] is False
        report = classify_changes(diff, left, right)
        assert [(c.change_type, c.element_fqn) for c in report.breaking_changes] == [
            ("field_made_non_nullable", "app.Summary")
        ]

    @pytest.mark.parametrize("version", [None, "0.4.0", "draft"])
    def test_a_baseline_with_no_usable_version_counts_as_older(self, version):
        report = self._report(
            {"kind": "text", "type": "Text"},
            _std(nullable=True),
            versions=(version, "0.5.0"),
        )
        assert report.breaking_changes == []
        assert report.safe_changes == []

    def test_an_optional_field_that_becomes_non_nullable_is_breaking(self):
        """The two entries are equal, so the raw diff is empty."""
        left = _with_order({"note": _std()}, ir_version="0.4.0")
        right = _with_order({"note": _std()}, ir_version="0.5.0")
        diff = diff_ir(left, right)
        assert diff["summary"]["has_changes"] is False
        report = classify_changes(diff, left, right)
        assert [(c.change_type, c.field_name) for c in report.breaking_changes] == [
            ("field_made_non_nullable", "note")
        ]
        assert report.safe_changes == []

    @pytest.mark.parametrize(
        ("left", "right"),
        [
            (_std(), _std(nullable=True)),
            (_std(default="new"), _std(default="new")),
            (_std(default="new"), _std(default="new", nullable=True)),
            (_std(required=True), _std(required=True)),
            (_std(identifier=True), _std(identifier=True)),
            ({"kind": "has_many", "target": "a.B"}, {"kind": "has_many"}),
            ({"kind": "reference", "target": "a.B"}, {"kind": "reference"}),
            (
                {"kind": "value_object_list", "required": True},
                {"kind": "value_object_list", "required": True},
            ),
            ({"kind": "value_object_list"}, {"kind": "value_object_list"}),
            (
                {"kind": "list", "content_type": "String"},
                {
                    "kind": "list",
                    "content_type": "String",
                    "nullable": True,
                    "content_nullable": True,
                },
            ),
            (
                {"kind": "dict", "type": "Dict"},
                {"kind": "standard", "type": "Dict", "nullable": True},
            ),
            (
                {"kind": "custom", "type": "Money", "required": True},
                {"kind": "standard", "type": "Money", "required": True},
            ),
        ],
    )
    def test_a_field_whose_meaning_is_unchanged_records_nothing(self, left, right):
        report = self._report(left, right)
        assert report.breaking_changes == []
        assert report.safe_changes == []

    def test_a_newer_baseline_gets_no_nullability_check(self):
        report = self._report(_std(nullable=True), _std(), versions=("0.5.0", "0.4.0"))
        assert report.breaking_changes == []
        assert report.safe_changes == []

    def test_a_renamed_event_field_compares_its_stored_type(self):
        report = _run(
            _with_event({"note": {"kind": "text", "type": "Text"}}, ir_version="0.4.0"),
            _with_event(
                {"remark": _std(nullable=True, renamed_from=["note"])},
                ir_version="0.5.0",
            ),
        )
        assert report.breaking_changes == []
        assert [c.change_type for c in report.safe_changes] == ["field_renamed"]


class TestContractFieldRename:
    @staticmethod
    def _ir(events: list[dict]) -> dict:
        return {
            "clusters": {},
            "projections": {},
            "flows": {"domain_services": {}, "process_managers": {}, "subscribers": {}},
            "contracts": {"events": events},
            "diagnostics": [],
            "domain": {"name": "Test"},
        }

    def test_published_event_field_rename_is_not_breaking(self):
        left = self._ir(
            [
                {
                    "fqn": "app.OrderPlaced",
                    "type": "App.OrderPlaced.v1",
                    "fields": {"name": _std()},
                }
            ]
        )
        right = self._ir(
            [
                {
                    "fqn": "app.OrderPlaced",
                    "type": "App.OrderPlaced.v1",
                    "fields": {"customer_name": _std(renamed_from=["name"])},
                }
            ]
        )
        result = diff_ir(left, right)

        contracts = result["contracts"]
        assert result["summary"]["has_breaking_changes"] is False
        assert contracts.get("breaking_changes", []) == []
        renamed = contracts.get("renamed_fields", [])
        assert len(renamed) == 1
        assert renamed[0]["field"] == "name"
        assert renamed[0]["renamed_to"] == "customer_name"

    def test_published_event_rename_with_type_change_is_breaking(self):
        left = self._ir(
            [
                {
                    "fqn": "app.OrderPlaced",
                    "type": "App.OrderPlaced.v1",
                    "fields": {"amount": _std("Integer")},
                }
            ]
        )
        right = self._ir(
            [
                {
                    "fqn": "app.OrderPlaced",
                    "type": "App.OrderPlaced.v1",
                    "fields": {"total": _std("Float", renamed_from=["amount"])},
                }
            ]
        )
        result = diff_ir(left, right)

        contracts = result["contracts"]
        assert result["summary"]["has_breaking_changes"] is True
        assert contracts.get("renamed_fields", []) == []
        assert any(
            b["type"] == "contract_field_type_changed"
            for b in contracts.get("breaking_changes", [])
        )

    def test_multiple_contract_renames_are_deterministically_ordered(self):
        """Rename detection walks the added fields in sorted order.

        The ``renamed_fields`` list then keeps one order on every run, whatever
        order the set iterates in.
        """
        left = self._ir(
            [
                {
                    "fqn": "app.OrderPlaced",
                    "type": "App.OrderPlaced.v1",
                    "fields": {"aaa": _std(), "bbb": _std()},
                }
            ]
        )
        right = self._ir(
            [
                {
                    "fqn": "app.OrderPlaced",
                    "type": "App.OrderPlaced.v1",
                    "fields": {
                        "zzz": _std(renamed_from=["bbb"]),
                        "yyy": _std(renamed_from=["aaa"]),
                    },
                }
            ]
        )
        renamed = diff_ir(left, right)["contracts"]["renamed_fields"]
        assert [r["renamed_to"] for r in renamed] == ["yyy", "zzz"]
        assert [r["field"] for r in renamed] == ["aaa", "bbb"]


def _evt(name: str, version: int, fields: dict) -> dict:
    """Return an event IR entry whose ``__version__`` and ``__type__`` carry *version*, as in real IR."""
    return _make_event(
        name,
        f"app.{name}",
        fields=fields,
        __version__=version,
        __type__=f"Test.{name}.v{version}",
    )


def _cluster_with_events(events: dict) -> dict:
    return _make_cluster("Order", events=events)


# Deprecation-aware removal covers internal and event-sourced events at element
# level, as well as published contracts.
class TestInternalEventDeprecationGrace:
    def test_deprecated_field_removed_past_removal_is_safe(self):
        left = _minimal_ir(
            clusters={
                "app.Order": _cluster_with_events(
                    {
                        "app.OrderPlaced": _evt(
                            "OrderPlaced",
                            1,
                            {
                                "legacy": _std(
                                    deprecated={"since": "0.15", "removal": "0.18"}
                                )
                            },
                        )
                    }
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _cluster_with_events(
                    {"app.OrderPlaced": _evt("OrderPlaced", 1, {})}
                )
            }
        )
        report = classify_changes(
            diff_ir(left, right), left, right, current_version="0.18"
        )
        assert report.is_breaking is False
        assert [c.change_type for c in report.safe_changes] == ["field_removed"]
        assert "expected removal" in report.safe_changes[0].message

    def test_deprecated_field_removed_before_removal_is_breaking(self):
        left = _minimal_ir(
            clusters={
                "app.Order": _cluster_with_events(
                    {
                        "app.OrderPlaced": _evt(
                            "OrderPlaced",
                            1,
                            {
                                "legacy": _std(
                                    deprecated={"since": "0.15", "removal": "0.18"}
                                )
                            },
                        )
                    }
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _cluster_with_events(
                    {"app.OrderPlaced": _evt("OrderPlaced", 1, {})}
                )
            }
        )
        report = classify_changes(
            diff_ir(left, right), left, right, current_version="0.16"
        )
        assert report.is_breaking is True
        # The diff leaves "before its removal version" out of the message, because
        # that claim needs a current_version.
        msg = report.breaking_changes[0].message
        assert "deprecated since v0.15" in msg
        assert "scheduled for removal in v0.18" in msg

    def test_deprecated_field_without_removal_version_is_breaking(self):
        left = _minimal_ir(
            clusters={
                "app.Order": _cluster_with_events(
                    {
                        "app.OrderPlaced": _evt(
                            "OrderPlaced",
                            1,
                            {"legacy": _std(deprecated={"since": "0.15"})},
                        )
                    }
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _cluster_with_events(
                    {"app.OrderPlaced": _evt("OrderPlaced", 1, {})}
                )
            }
        )
        report = classify_changes(
            diff_ir(left, right), left, right, current_version="0.20"
        )
        assert report.is_breaking is True
        assert "no removal version set" in report.breaking_changes[0].message

    def test_non_deprecated_field_removal_stays_breaking(self):
        left = _minimal_ir(
            clusters={
                "app.Order": _cluster_with_events(
                    {"app.OrderPlaced": _evt("OrderPlaced", 1, {"legacy": _std()})}
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _cluster_with_events(
                    {"app.OrderPlaced": _evt("OrderPlaced", 1, {})}
                )
            }
        )
        report = classify_changes(diff_ir(left, right), left, right)
        assert report.is_breaking is True
        assert report.breaking_changes[0].change_type == "field_removed"


_DUE = {"since": "2.0", "removal": "2.3"}


def _removed(element_type: str, deprecated: dict | None) -> tuple[dict, dict]:
    """Return an IR holding ``app.Old`` of *element_type*, and the same IR without it."""
    entry = {"element_type": element_type, "fields": {}, "fqn": "app.Old"}
    if deprecated is not None:
        entry["deprecated"] = deprecated
    old = {"app.Old": entry}
    if element_type == "AGGREGATE":
        return _minimal_ir(clusters={"app.Old": {"aggregate": entry}}), _minimal_ir()
    if element_type == "PROJECTION":
        return _minimal_ir(projections={"app.Old": {"projection": entry}}), (
            _minimal_ir()
        )
    if element_type == "UNPLACED_VALUE_OBJECT":
        entry["element_type"] = "VALUE_OBJECT"
        return _minimal_ir(value_objects=old), _minimal_ir()
    if element_type == "PROJECTION_DATABASE_MODEL":
        entry["element_type"] = "DATABASE_MODEL"
        return (
            _minimal_ir(
                projections={
                    "app.View": _make_projection_group("View", database_models=old)
                }
            ),
            _minimal_ir(projections={"app.View": _make_projection_group("View")}),
        )
    section = {
        "ENTITY": "entities",
        "VALUE_OBJECT": "value_objects",
        "COMMAND": "commands",
        "EVENT": "events",
        "DATABASE_MODEL": "database_models",
    }[element_type]
    return (
        _minimal_ir(clusters={"app.Order": _make_cluster("Order", **{section: old})}),
        _minimal_ir(clusters={"app.Order": _make_cluster("Order")}),
    )


def _rated(report: CompatibilityReport) -> dict[str, str]:
    """Return the severity of each entry, keyed by its element."""
    changes = [*report.breaking_changes, *report.safe_changes]
    rated = {c.element_fqn: c.severity for c in changes}
    assert len(rated) == len(changes)
    return rated


class TestRemovedElementDeprecationGrace:
    @pytest.mark.parametrize(
        "element_type",
        [
            "AGGREGATE",
            "ENTITY",
            "VALUE_OBJECT",
            "UNPLACED_VALUE_OBJECT",
            "COMMAND",
            "EVENT",
            "DATABASE_MODEL",
            "PROJECTION",
            "PROJECTION_DATABASE_MODEL",
        ],
    )
    @pytest.mark.parametrize(
        ("deprecated", "current_version", "severity"),
        [
            pytest.param(_DUE, "2.3", "safe", id="at_removal"),
            pytest.param(_DUE, "2.2", "breaking", id="before_removal"),
            pytest.param(_DUE, None, "breaking", id="no_current_version"),
            pytest.param({"since": "2.0"}, "9.0", "breaking", id="no_removal_version"),
            pytest.param(None, "9.0", "breaking", id="not_deprecated"),
        ],
    )
    def test_removal_follows_the_deprecation(
        self, element_type, deprecated, current_version, severity
    ):
        left, right = _removed(element_type, deprecated)
        report = _run(left, right, current_version)
        assert _rated(report) == {"app.Old": severity}
        (change,) = [*report.breaking_changes, *report.safe_changes]
        assert change.change_type == "element_removed"
        assert ("expected removal, deprecated since v2.0" in change.message) == (
            severity == "safe"
        )

    @pytest.mark.parametrize(
        ("section", "element_type"),
        [
            ("entities", "ENTITY"),
            ("value_objects", "VALUE_OBJECT"),
            ("commands", "COMMAND"),
            ("events", "EVENT"),
            ("database_models", "DATABASE_MODEL"),
        ],
    )
    def test_removed_entry_that_is_not_an_object_is_refused(
        self, section, element_type
    ):
        cluster = _make_cluster("Order", **{section: {"app.Old": "x"}})
        left = _minimal_ir(clusters={"app.Order": cluster})
        right = _minimal_ir(clusters={"app.Order": _make_cluster("Order")})
        with pytest.raises(
            ConfigurationError, match=f"The entry of {element_type} 'app.Old'"
        ):
            _run(left, right, "2.3")

    def test_removed_projection_model_that_is_not_an_object_is_refused(self):
        group = _make_projection_group("View", database_models={"app.Old": "x"})
        left = _minimal_ir(projections={"app.View": group})
        right = _minimal_ir(projections={"app.View": _make_projection_group("View")})
        with pytest.raises(
            ConfigurationError, match="The entry of DATABASE_MODEL 'app.Old'"
        ):
            _run(left, right, "2.3")

    @pytest.mark.parametrize("placed", [True, False], ids=["in_cluster", "unplaced"])
    def test_removed_value_object_that_a_saved_field_names_is_refused(self, placed):
        fields = {"old": {"kind": "value_object", "target": "app.Old"}}
        entry = {"app.Old": "x"}
        cluster = _make_cluster(
            "Order", fields=fields, value_objects=entry if placed else None
        )
        left = _minimal_ir(clusters={"app.Order": cluster})
        if not placed:
            left["value_objects"] = entry
        right = _minimal_ir(clusters={"app.Order": _make_cluster("Order", fields)})
        left["ir_version"] = right["ir_version"] = "0.5.0"
        with pytest.raises(
            ConfigurationError, match="The entry of VALUE_OBJECT 'app.Old'"
        ):
            _run(left, right, "2.3")

    @pytest.mark.parametrize(
        ("section", "key", "element_type"),
        [
            ("clusters", "aggregate", "AGGREGATE"),
            ("projections", "projection", "PROJECTION"),
        ],
    )
    def test_removed_parent_that_is_not_an_object_is_refused(
        self, section, key, element_type
    ):
        left = _minimal_ir(**{section: {"app.Old": {key: "x"}}})
        diff = {section: {"removed": {"app.Old": {}}}}
        with pytest.raises(
            ConfigurationError, match=f"The entry of {element_type} 'app.Old'"
        ):
            classify_changes(diff, left, _minimal_ir(), "2.3")

    @pytest.mark.parametrize("current_version", [None, "2.2", "2.3"])
    def test_removing_a_deprecated_handler_is_never_breaking(self, current_version):
        handler = {"element_type": "EVENT_HANDLER", "deprecated": _DUE}
        cluster = _make_cluster("Order")
        left = _minimal_ir(
            clusters={"app.Order": {**cluster, "event_handlers": {"app.H": handler}}}
        )
        right = _minimal_ir(clusters={"app.Order": cluster})
        assert _rated(_run(left, right, current_version)) == {}


class TestRemovedFieldDeprecationGrace:
    @pytest.mark.parametrize(
        "section",
        ["aggregate", "entities", "value_objects", "commands", "events", "projection"],
    )
    @pytest.mark.parametrize("event_sourced", [False, True])
    @pytest.mark.parametrize(
        ("deprecated", "current_version", "severity"),
        [
            pytest.param(_DUE, "2.3", "safe", id="at_removal"),
            pytest.param(_DUE, "2.2", "breaking", id="before_removal"),
            pytest.param(_DUE, None, "breaking", id="no_current_version"),
            pytest.param({"since": "2.0"}, "9.0", "breaking", id="no_removal_version"),
            pytest.param(None, "9.0", "breaking", id="not_deprecated"),
        ],
    )
    def test_removal_follows_the_deprecation(
        self, section, event_sourced, deprecated, current_version, severity
    ):
        def ir(fields: dict) -> dict:
            if section == "projection":
                group = _make_projection_group("View")
                group["projection"]["fields"] = fields
                return _minimal_ir(projections={"app.View": group})
            options = {"is_event_sourced": event_sourced}
            if section == "aggregate":
                cluster = _make_cluster("Order", fields=fields, options=options)
            else:
                entry = {
                    "element_type": "ELEMENT",
                    "fqn": "app.Holder",
                    "fields": fields,
                }
                cluster = _make_cluster(
                    "Order", options=options, **{section: {"app.Holder": entry}}
                )
            return _minimal_ir(clusters={"app.Order": cluster})

        legacy = _std(deprecated=deprecated) if deprecated else _std()
        report = _run(ir({"legacy": legacy}), ir({}), current_version)
        changes = [*report.breaking_changes, *report.safe_changes]
        assert [(c.change_type, c.field_name, c.severity) for c in changes] == [
            ("field_removed", "legacy", severity)
        ]


class TestElementsThatMove:
    @staticmethod
    def _ir(holder: str | None, section: str, **entry: object) -> dict:
        """Return an IR with two aggregates, and ``app.Moved`` in *holder*.

        With no *holder*, no cluster places it.
        """
        moved = {"app.Moved": {"element_type": "ELEMENT", "fields": {}, **entry}}
        names = ("Cart", "Order")
        return _minimal_ir(
            clusters={
                f"app.{name}": _make_cluster(
                    name, **({section: moved} if name == holder else {})
                )
                for name in names
            },
            value_objects=moved if holder is None else {},
        )

    @pytest.mark.parametrize(
        "section", ["entities", "value_objects", "commands", "events"]
    )
    @pytest.mark.parametrize("current_version", ["2.3", None])
    def test_a_move_to_another_cluster_is_breaking(self, section, current_version):
        left = self._ir("Cart", section, deprecated=_DUE)
        right = self._ir("Order", section, deprecated=_DUE)
        report = _run(left, right, current_version)
        (change,) = report.breaking_changes
        assert (change.element_fqn, change.change_type) == (
            "app.Moved",
            "element_removed",
        )
        assert change.message.endswith("the new IR holds it in another place")
        assert [c.change_type for c in report.safe_changes] == ["element_added"]

    def test_a_value_object_that_leaves_every_cluster_is_breaking(self):
        left = self._ir("Cart", "value_objects", deprecated=_DUE)
        right = self._ir(None, "value_objects", deprecated=_DUE)
        (change,) = _run(left, right, "2.3").breaking_changes
        assert change.element_fqn == "app.Moved"

    def test_a_child_that_moves_when_its_aggregate_goes_is_breaking(self):
        left = self._ir("Cart", "events", deprecated=_DUE)
        left["clusters"]["app.Cart"]["aggregate"]["deprecated"] = _DUE
        right = self._ir("Order", "events", deprecated=_DUE)
        del right["clusters"]["app.Cart"]
        report = _run(left, right, "2.3")
        assert [c.element_fqn for c in report.breaking_changes] == ["app.Moved"]
        assert "app.Cart" in {c.element_fqn for c in report.safe_changes}

    def test_a_database_model_that_moves_to_another_projection_is_breaking(self):
        model = {"app.M": {"element_type": "DATABASE_MODEL", "deprecated": _DUE}}

        def ir(holder: str) -> dict:
            return _minimal_ir(
                projections={
                    f"app.{name}": _make_projection_group(
                        name, database_models=model if name == holder else {}
                    )
                    for name in ("Open", "Closed")
                }
            )

        (change,) = _run(ir("Open"), ir("Closed"), "2.3").breaking_changes
        assert change.element_fqn == "app.M"


class TestElementsRemovedWithTheirParent:
    @staticmethod
    def _order(**aggregate: object) -> dict:
        cluster = _make_cluster(
            "Order",
            events={
                "app.Placed": _make_event("Placed", "app.Placed"),
                "app.Shipped": _make_event("Shipped", "app.Shipped", deprecated=_DUE),
                "app.OrderFactEvent": _make_event(
                    "OrderFactEvent",
                    "app.OrderFactEvent",
                    is_fact_event=True,
                    auto_generated=True,
                ),
            },
            entities={"app.Item": _make_entity("Item", "app.Item")},
        )
        cluster["aggregate"].update(aggregate)
        return _minimal_ir(clusters={"app.Order": cluster})

    def test_each_child_of_an_expected_removal_needs_its_own_deprecation(self):
        report = _run(self._order(deprecated=_DUE), _minimal_ir(), "2.3")
        assert _rated(report) == {
            "app.Order": "safe",
            "app.Shipped": "safe",
            "app.Placed": "breaking",
            "app.Item": "breaking",
        }

    @pytest.mark.parametrize("event_sourced", [False, True])
    @pytest.mark.parametrize(
        "section",
        ["entities", "value_objects", "commands", "events", "database_models"],
    )
    def test_every_child_type_is_rated(self, section, event_sourced):
        children = {
            "app.Old": {"element_type": "ELEMENT", "fields": {}, "deprecated": _DUE},
            "app.New": {"element_type": "ELEMENT", "fields": {}},
        }
        cluster = _make_cluster(
            "Order",
            options={"is_event_sourced": event_sourced},
            **{section: children},
        )
        cluster["aggregate"]["deprecated"] = _DUE
        left = _minimal_ir(clusters={"app.Order": cluster})
        assert _rated(_run(left, _minimal_ir(), "2.3")) == {
            "app.Order": "safe",
            "app.Old": "safe",
            "app.New": "breaking",
        }

    def test_an_event_removed_with_its_handler_gives_one_safe_entry(self):
        options = {"is_event_sourced": True}
        left_cluster = _make_cluster(
            "Order",
            events={"app.Old": _make_event("Old", "app.Old", deprecated=_DUE)},
            options=options,
        )
        left_cluster["aggregate"]["apply_handlers"] = {"app.Old": "on_old"}
        right_cluster = _make_cluster("Order", options=options)
        report = _run(
            _minimal_ir(clusters={"app.Order": left_cluster}),
            _minimal_ir(clusters={"app.Order": right_cluster}),
            "2.3",
        )
        assert _rated(report) == {"app.Old": "safe"}

    def test_a_breaking_aggregate_removal_gives_one_entry(self):
        report = _run(self._order(deprecated=_DUE), _minimal_ir(), "2.2")
        assert _rated(report) == {"app.Order": "breaking"}

    @pytest.mark.parametrize(
        ("current_version", "rated"),
        [
            ("2.3", {"app.View": "safe", "app.Old": "safe", "app.New": "breaking"}),
            ("2.2", {"app.View": "breaking"}),
        ],
    )
    def test_database_models_of_a_projection(self, current_version, rated):
        model = {"element_type": "DATABASE_MODEL"}
        group = _make_projection_group(
            "View",
            database_models={
                "app.Old": {**model, "deprecated": _DUE},
                "app.New": model,
            },
        )
        group["projection"]["deprecated"] = _DUE
        left = _minimal_ir(projections={"app.View": group})
        assert _rated(_run(left, _minimal_ir(), current_version)) == rated

    @pytest.mark.parametrize(
        ("options", "columns", "breaking"),
        [
            ({}, {}, []),
            (
                {"schema_name": "legacy_orders"},
                {},
                ["Table name changes from 'legacy_orders' to 'order'"],
            ),
            (
                {"database_type": "memory"},
                {"name": "full_name"},
                ["Field 'name' changes its stored name from 'full_name' to 'name'"],
            ),
        ],
    )
    def test_an_expected_database_model_removal_keeps_a_stored_name_change_breaking(
        self, options, columns, breaking
    ):
        def ir(*, with_model: bool) -> dict:
            order = type(
                "Order",
                (Aggregate,),
                {"__module__": "shop", **field_namespace({"name": str})},
            )
            if not with_model:
                return shared.build_ir(order)
            model = type(
                "OrderModel",
                (DatabaseModel,),
                {"__module__": "shop", **columns},
                part_of=order,
                deprecated=_DUE,
                **options,
            )
            return shared.build_ir(order, model)

        report = _run(ir(with_model=True), ir(with_model=False), "2.3")
        assert [c.change_type for c in report.safe_changes] == ["element_removed"]
        assert [
            (c.change_type, c.message.split(" in ")[0]) for c in report.breaking_changes
        ] == [("stored_name_changed", message) for message in breaking]


class TestDeprecatedFieldOfAnAggregateWithFactEvents:
    @staticmethod
    def _build(*, fact_events: bool = True, **declared: object) -> dict:
        order = type(
            "Order",
            (Aggregate,),
            {
                "__module__": "shop",
                "__annotations__": {"name": str, **dict.fromkeys(declared, str | None)},
                **declared,
            },
            fact_events=fact_events,
        )
        return shared.build_ir(order)

    @staticmethod
    def _removals(report: CompatibilityReport) -> list[tuple[str, str, str]]:
        return sorted(
            (c.element_fqn.rsplit(".", 1)[-1], c.field_name or "", c.severity)
            for c in [*report.breaking_changes, *report.safe_changes]
        )

    @pytest.mark.parametrize(
        ("current_version", "severity"),
        [("2.3", "safe"), ("2.2", "breaking"), (None, "breaking")],
    )
    def test_the_fact_event_field_follows_the_aggregate_field(
        self, current_version, severity
    ):
        left = self._build(fax=field(default=None, deprecated=_DUE))
        report = _run(left, self._build(), current_version)
        assert self._removals(report) == [
            ("Order", "fax", severity),
            ("OrderFactEvent", "fax", severity),
        ]

    @pytest.mark.parametrize("holds_many", [True, False])
    @pytest.mark.parametrize(
        ("options", "severity"), [({"deprecated": _DUE}, "safe"), ({}, "breaking")]
    )
    def test_the_field_that_holds_a_child_entity_needs_its_own_deprecation(
        self, holds_many, options, severity
    ):
        item = type(
            "Item",
            (Entity,),
            {"__module__": "shop", **field_namespace({"code": (str | None, None)})},
            part_of="Order",
            deprecated=_DUE,
        )
        held = (
            (list[item], field(default_factory=list, **options))
            if holds_many
            else (item | None, field(default=None, **options))
        )
        order = type(
            "Order",
            (Aggregate,),
            {"__module__": "shop", **field_namespace({"name": str, "held": held})},
            fact_events=True,
        )
        report = _run(shared.build_ir(order, item), self._build(), "2.3")
        assert self._removals(report) == [
            ("Item", "", "safe"),
            ("Order", "held", severity),
            ("OrderFactEvent", "held", severity),
        ]

    @staticmethod
    def _order_with_parts(*, deprecated: bool, event_sourced: bool) -> dict:
        """Return the IR of ``Order``, its ``Item`` list and each item's ``Part`` list."""

        def entity(name: str, part_of: str, **declared: tuple) -> type:
            if deprecated:
                legacy = field(default=None, deprecated=_DUE)
                declared["legacy"] = (str | None, legacy)
            return type(
                name,
                (Entity,),
                {"__module__": "shop", **field_namespace(declared)},
                part_of=part_of,
            )

        part = entity("Part", "Item", code=(str | None, None))
        item = entity("Item", "Order", parts=(list[part], field(default_factory=list)))
        order = type(
            "Order",
            (Aggregate,),
            {
                "__module__": "shop",
                **field_namespace({"items": (list[item], field(default_factory=list))}),
            },
            fact_events=True,
            event_sourced=event_sourced,
        )
        return shared.build_ir(order, item, part)

    @pytest.mark.parametrize("event_sourced", [False, True])
    @pytest.mark.parametrize(
        ("current_version", "severity"),
        [("2.3", "safe"), ("2.2", "breaking"), (None, "breaking")],
    )
    def test_the_fact_event_field_follows_the_child_entity_field(
        self, event_sourced, current_version, severity
    ):
        left = self._order_with_parts(deprecated=True, event_sourced=event_sourced)
        right = self._order_with_parts(deprecated=False, event_sourced=event_sourced)
        report = _run(left, right, current_version)
        assert self._removals(report) == [
            ("Item", "legacy", severity),
            ("OrderFactEvent", "items.legacy", severity),
            ("OrderFactEvent", "items.parts.legacy", severity),
            ("Part", "legacy", severity),
        ]
        for change in report.breaking_changes:
            names_option = "--current-version" in change.message
            assert names_option == (current_version is None)

    def test_the_fact_event_field_follows_a_value_object_with_a_computed_method(self):
        def ir(**declared: object) -> dict:
            @computed
            def label(self) -> str:
                return self.city

            address = type(
                "Address",
                (ValueObject,),
                {
                    "__module__": "shop",
                    "label": label,
                    **field_namespace({"city": str, **declared}),
                },
            )
            order = type(
                "Order",
                (Aggregate,),
                {
                    "__module__": "shop",
                    **field_namespace({"ship_to": (address | None, None)}),
                },
                fact_events=True,
            )
            return shared.build_ir(address, order)

        left = ir(legacy=(str | None, field(default=None, deprecated=_DUE)))
        assert self._removals(_run(left, ir(), "2.3")) == [
            ("Address", "legacy", "safe"),
            ("OrderFactEvent", "ship_to.legacy", "safe"),
        ]

    def test_a_field_with_no_deprecation_stays_breaking_beside_a_deprecated_one(self):
        left = self._build(
            fax=field(default=None, deprecated=_DUE), phone=field(default=None)
        )
        assert self._removals(_run(left, self._build(), "2.3")) == [
            ("Order", "fax", "safe"),
            ("Order", "phone", "breaking"),
            ("OrderFactEvent", "fax", "safe"),
            ("OrderFactEvent", "phone", "breaking"),
        ]

    def test_turning_fact_events_off_stays_breaking(self):
        left = self._build(fax=field(default=None, deprecated=_DUE))
        right = self._build(fact_events=False, fax=field(default=None, deprecated=_DUE))
        assert self._removals(_run(left, right, "2.3")) == [
            ("OrderFactEvent", "", "breaking")
        ]

    def test_an_event_declared_by_hand_keeps_its_own_deprecation(self):
        def ir(fields: dict) -> dict:
            event = _make_event("State", "app.State", fields, is_fact_event=True)
            return _minimal_ir(
                clusters={
                    "app.Order": _make_cluster(
                        "Order",
                        fields={"fax": _std(deprecated=_DUE)},
                        events={"app.State": event},
                    )
                }
            )

        assert _rated(_run(ir({"fax": _std()}), ir({}), "2.3")) == {
            "app.State": "breaking"
        }


class TestUpcasterMitigation:
    @staticmethod
    def _ir(events: dict, upcasters: dict | None = None) -> dict:
        overrides: dict = {"clusters": {"app.Order": _cluster_with_events(events)}}
        if upcasters is not None:
            overrides["upcasters"] = upcasters
        return _minimal_ir(**overrides)

    def test_covered_version_bump_is_not_breaking(self):
        left = self._ir(
            {"app.OrderPlaced": _evt("OrderPlaced", 1, {"amount": _std("Float")})}
        )
        right = self._ir(
            {"app.OrderPlaced": _evt("OrderPlaced", 2, {})},
            upcasters={"OrderPlaced": [{"from_version": 1, "to_version": 2}]},
        )
        report = classify_changes(diff_ir(left, right), left, right)
        assert report.is_breaking is False
        assert {c.change_type for c in report.safe_changes} == {
            "field_removed",
            "type_string_changed",
        }
        assert all(
            c.mitigated_by == "upcaster OrderPlaced v1->v2" for c in report.safe_changes
        )

    def test_version_bump_without_upcaster_is_breaking(self):
        left = self._ir(
            {"app.OrderPlaced": _evt("OrderPlaced", 1, {"amount": _std("Float")})}
        )
        right = self._ir({"app.OrderPlaced": _evt("OrderPlaced", 2, {})})
        report = classify_changes(diff_ir(left, right), left, right)
        assert report.is_breaking is True

    @pytest.mark.parametrize(
        "edges, verdict, citation",
        [
            ([(1, 2)], "BACKWARD", "upcaster OrderPlaced v1->v2"),
            ([], "NONE", None),
        ],
    )
    def test_an_upcaster_supplies_an_added_field_with_no_avro_default(
        self, edges, verdict, citation
    ):
        tags = {**_std("List"), "content_type": "String", "default": "<callable>"}
        left = self._ir({"app.OrderPlaced": _evt("OrderPlaced", 1, {})})
        right = self._ir(
            {"app.OrderPlaced": _evt("OrderPlaced", 2, {"tags": tags})},
            upcasters={
                "OrderPlaced": [{"from_version": a, "to_version": b} for a, b in edges]
            },
        )
        for ir in (left, right):
            ir["ir_version"] = "0.5.0"
        report = classify_changes(diff_ir(left, right), left, right)
        [added] = [
            c for c in report.safe_changes if c.change_type == "optional_field_added"
        ]
        assert added.mitigated_by == citation
        assert report.avro_verdict == verdict

    def test_an_added_field_with_an_avro_default_cites_no_upcaster(self):
        count = {**_std("Integer"), "default": 0}
        left = self._ir({"app.OrderPlaced": _evt("OrderPlaced", 1, {})})
        right = self._ir(
            {"app.OrderPlaced": _evt("OrderPlaced", 2, {"count": count})},
            upcasters={"OrderPlaced": [{"from_version": 1, "to_version": 2}]},
        )
        for ir in (left, right):
            ir["ir_version"] = "0.5.0"
        report = classify_changes(diff_ir(left, right), left, right)
        [added] = [
            c for c in report.safe_changes if c.change_type == "optional_field_added"
        ]
        assert added.mitigated_by is None

    def test_multi_step_chain_mitigates(self):
        left = self._ir(
            {"app.OrderPlaced": _evt("OrderPlaced", 1, {"amount": _std("Float")})}
        )
        right = self._ir(
            {"app.OrderPlaced": _evt("OrderPlaced", 3, {})},
            upcasters={
                "OrderPlaced": [
                    {"from_version": 1, "to_version": 2},
                    {"from_version": 2, "to_version": 3},
                ]
            },
        )
        report = classify_changes(diff_ir(left, right), left, right)
        assert report.is_breaking is False

    def test_upcaster_gap_leaves_change_breaking(self):
        left = self._ir(
            {"app.OrderPlaced": _evt("OrderPlaced", 1, {"amount": _std("Float")})}
        )
        right = self._ir(
            {"app.OrderPlaced": _evt("OrderPlaced", 3, {})},
            upcasters={"OrderPlaced": [{"from_version": 2, "to_version": 3}]},
        )
        report = classify_changes(diff_ir(left, right), left, right)
        assert report.is_breaking is True

    def test_upcaster_for_a_different_event_does_not_mitigate(self):
        left = self._ir(
            {"app.OrderPlaced": _evt("OrderPlaced", 1, {"amount": _std("Float")})}
        )
        right = self._ir(
            {"app.OrderPlaced": _evt("OrderPlaced", 2, {})},
            upcasters={"OtherEvent": [{"from_version": 1, "to_version": 2}]},
        )
        report = classify_changes(diff_ir(left, right), left, right)
        assert report.is_breaking is True

    def test_mitigation_leaves_unrelated_breaking_changes(self):
        left = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    fields={"legacy": _std()},
                    events={
                        "app.OrderPlaced": _evt(
                            "OrderPlaced", 1, {"amount": _std("Float")}
                        )
                    },
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    fields={},
                    events={"app.OrderPlaced": _evt("OrderPlaced", 2, {})},
                )
            },
            upcasters={"OrderPlaced": [{"from_version": 1, "to_version": 2}]},
        )
        report = classify_changes(diff_ir(left, right), left, right)
        assert report.is_breaking is True
        assert [c.change_type for c in report.breaking_changes] == ["field_removed"]
        assert report.breaking_changes[0].element_fqn == "app.Order"
        assert any(c.mitigated_by for c in report.safe_changes)

    def test_same_version_field_change_is_not_mitigated(self):
        """An upcaster does not cover an in-place change at the same version, because no version bump happened."""
        left = self._ir(
            {"app.OrderPlaced": _evt("OrderPlaced", 2, {"amount": _std("Float")})}
        )
        right = self._ir(
            {"app.OrderPlaced": _evt("OrderPlaced", 2, {})},
            upcasters={"OrderPlaced": [{"from_version": 1, "to_version": 2}]},
        )
        report = classify_changes(diff_ir(left, right), left, right)
        assert report.is_breaking is True

    def test_added_event_is_skipped_by_mitigation(self):
        """The mitigation pass skips a newly added event, which has no prior version to bump from.

        An unrelated breaking change keeps the pass running, so the test reaches
        the skip branch.
        """
        left = _minimal_ir(
            clusters={"app.Order": _make_cluster("Order", fields={"legacy": _std()})}
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    fields={},
                    events={"app.NewEvent": _evt("NewEvent", 2, {})},
                )
            },
            upcasters={"NewEvent": [{"from_version": 1, "to_version": 2}]},
        )
        report = classify_changes(diff_ir(left, right), left, right)
        assert report.is_breaking is True
        assert [c.change_type for c in report.breaking_changes] == ["field_removed"]

    def test_event_without_version_is_not_mitigated(self):
        left_event = _make_event("OrderPlaced", "app.OrderPlaced", {"amount": _std()})
        right_event = _make_event("OrderPlaced", "app.OrderPlaced", {})
        del left_event["__version__"]
        del right_event["__version__"]
        left = self._ir({"app.OrderPlaced": left_event})
        right = self._ir(
            {"app.OrderPlaced": right_event},
            upcasters={"OrderPlaced": [{"from_version": 1, "to_version": 2}]},
        )
        report = classify_changes(diff_ir(left, right), left, right)
        assert report.is_breaking is True

    def test_visibility_flip_riding_a_mitigated_bump_stays_breaking(self):
        left_event = _make_event(
            "OrderPlaced",
            "app.OrderPlaced",
            {"amount": _std("Float")},
            __version__=1,
            __type__="Test.OrderPlaced.v1",
            published=True,
        )
        # `_evt` sets no `published` key, so the v2 event is internal.
        right_event = _evt("OrderPlaced", 2, {})
        left = self._ir({"app.OrderPlaced": left_event})
        right = self._ir(
            {"app.OrderPlaced": right_event},
            upcasters={"OrderPlaced": [{"from_version": 1, "to_version": 2}]},
        )
        report = classify_changes(diff_ir(left, right), left, right)
        assert report.is_breaking is True
        assert [c.change_type for c in report.breaking_changes] == [
            "visibility_public_to_internal"
        ]
        assert {c.change_type for c in report.safe_changes} == {
            "field_removed",
            "type_string_changed",
        }


class TestUpcasterCoverageReachesEveryStoredVersion:
    """A bump is covered only when every version still in the store reaches the new one and the chain's key did not move."""

    @staticmethod
    def _ir(events: dict, upcasters: dict | None = None) -> dict:
        overrides: dict = {"clusters": {"app.Order": _cluster_with_events(events)}}
        if upcasters is not None:
            overrides["upcasters"] = upcasters
        return _minimal_ir(**overrides)

    def test_deleted_earlier_edge_strands_old_payloads(self):
        # A check that asks only whether v2 reaches v3 would call this bump covered.
        left = self._ir(
            {"app.OrderPlaced": _evt("OrderPlaced", 2, {"amount": _std("Float")})},
            upcasters={
                "OrderPlaced": [
                    {"from_version": 1, "to_version": 2},
                ]
            },
        )
        right = self._ir(
            {"app.OrderPlaced": _evt("OrderPlaced", 3, {})},
            upcasters={"OrderPlaced": [{"from_version": 2, "to_version": 3}]},
        )
        report = classify_changes(diff_ir(left, right), left, right)
        assert report.is_breaking is True
        assert "field_removed" in {c.change_type for c in report.breaking_changes}

    def test_intact_chain_from_v1_still_covers_the_bump(self):
        left = self._ir(
            {"app.OrderPlaced": _evt("OrderPlaced", 2, {"amount": _std("Float")})},
            upcasters={"OrderPlaced": [{"from_version": 1, "to_version": 2}]},
        )
        right = self._ir(
            {"app.OrderPlaced": _evt("OrderPlaced", 3, {})},
            upcasters={
                "OrderPlaced": [
                    {"from_version": 1, "to_version": 2},
                    {"from_version": 2, "to_version": 3},
                ]
            },
        )
        report = classify_changes(diff_ir(left, right), left, right)
        assert report.is_breaking is False
        assert all(
            c.mitigated_by == "upcaster OrderPlaced v2->v3" for c in report.safe_changes
        )

    def test_gap_check_matches_the_build_time_diagnostic(self):
        """The diff applies the same rule as `UPCASTER_GAP`, so the two cannot disagree about one registry."""
        edges = [(2, 3)]
        assert missing_upcaster_source_versions(edges, 3) == [1]

    def test_renamed_event_class_earns_nothing(self):
        # The chain is keyed by the type string's base. After the class rename,
        # the registry keys the upcaster chain by `Test.OrderSubmitted`. No chain
        # applies to a stored `Test.OrderPlaced.v1` message, whatever the chain's
        # edges say.
        left = self._ir(
            {"app.OrderPlaced": _evt("OrderPlaced", 1, {"amount": _std("Float")})}
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _cluster_with_events(
                    {
                        "app.OrderPlaced": _make_event(
                            "OrderSubmitted",
                            "app.OrderPlaced",
                            fields={},
                            __version__=2,
                            __type__="Test.OrderSubmitted.v2",
                        )
                    }
                )
            },
            upcasters={"OrderSubmitted": [{"from_version": 1, "to_version": 2}]},
        )
        report = classify_changes(diff_ir(left, right), left, right)
        assert report.is_breaking is True

    def test_renamed_domain_earns_nothing(self):
        """The domain is the other half of the type string's base, so a domain rename moves the registered key too."""
        left = self._ir(
            {"app.OrderPlaced": _evt("OrderPlaced", 1, {"amount": _std("Float")})}
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _cluster_with_events(
                    {
                        "app.OrderPlaced": _make_event(
                            "OrderPlaced",
                            "app.OrderPlaced",
                            fields={},
                            __version__=2,
                            __type__="Ordering.OrderPlaced.v2",
                        )
                    }
                )
            },
            upcasters={"OrderPlaced": [{"from_version": 1, "to_version": 2}]},
        )
        report = classify_changes(diff_ir(left, right), left, right)
        assert report.is_breaking is True

    def test_version_only_type_string_move_still_covers(self):
        left = self._ir(
            {"app.OrderPlaced": _evt("OrderPlaced", 1, {"amount": _std("Float")})}
        )
        right = self._ir(
            {"app.OrderPlaced": _evt("OrderPlaced", 2, {})},
            upcasters={"OrderPlaced": [{"from_version": 1, "to_version": 2}]},
        )
        report = classify_changes(diff_ir(left, right), left, right)
        assert report.is_breaking is False

    def test_event_with_no_type_string_is_decided_on_its_versions(self):
        """A missing `__type__` on both sides compares equal, so the version rule decides."""
        left = _minimal_ir(
            clusters={
                "app.Order": _cluster_with_events(
                    {
                        "app.OrderPlaced": _make_event(
                            "OrderPlaced",
                            "app.OrderPlaced",
                            fields={"amount": _std("Float")},
                            __version__=1,
                            __type__=None,
                        )
                    }
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _cluster_with_events(
                    {
                        "app.OrderPlaced": _make_event(
                            "OrderPlaced",
                            "app.OrderPlaced",
                            fields={},
                            __version__=2,
                            __type__=None,
                        )
                    }
                )
            },
            upcasters={"OrderPlaced": [{"from_version": 1, "to_version": 2}]},
        )
        report = classify_changes(diff_ir(left, right), left, right)
        assert report.is_breaking is False


class TestRenameOnEventStillSafe:
    def test_declared_rename_on_es_event_is_safe(self):
        left = _minimal_ir(
            clusters={
                "app.Order": _cluster_with_events(
                    {"app.OrderPlaced": _evt("OrderPlaced", 1, {"name": _std()})}
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _cluster_with_events(
                    {
                        "app.OrderPlaced": _evt(
                            "OrderPlaced",
                            1,
                            {"customer_name": _std(renamed_from=["name"])},
                        )
                    }
                )
            }
        )
        report = classify_changes(diff_ir(left, right), left, right)
        assert report.is_breaking is False
        assert [c.change_type for c in report.safe_changes] == ["field_renamed"]


def _es_options(stream_category: str | None = "order", **overrides: object) -> dict:
    options: dict = {
        "auto_add_id_field": True,
        "fact_events": False,
        "is_event_sourced": True,
        "limit": 100,
        "provider": "default",
        "schema_name": None,
        "stream_category": stream_category,
    }
    options.update(overrides)
    return options


def _es_cluster(
    fields: dict | None = None,
    events: dict | None = None,
    apply_handlers: dict | None = None,
    identity_field: str = "id",
    options: dict | None = None,
) -> dict:
    cluster = _make_cluster(
        "Order",
        fields=fields if fields is not None else {"id": _std(), "note": _std()},
        events=events,
        options=options or _es_options(),
    )
    cluster["aggregate"]["identity_field"] = identity_field
    cluster["aggregate"]["apply_handlers"] = (
        apply_handlers
        if apply_handlers is not None
        else {"app.OrderPlaced": "on_order_placed"}
    )
    return cluster


def _types(report: CompatibilityReport) -> set[str]:
    return {c.change_type for c in report.breaking_changes}


# A replay hazard is a change that stops an event-sourced aggregate from being
# rebuilt. The diff reports each one as a breaking change of its own.
@pytest.mark.no_test_domain
class TestReplayHazards:
    def test_stream_category_move_is_breaking(self):
        left = _minimal_ir(clusters={"app.Order": _es_cluster()})
        right = _minimal_ir(
            clusters={"app.Order": _es_cluster(options=_es_options("orders"))}
        )
        report = _run(left, right)
        assert report.is_breaking is True
        assert "stream_category_changed" in _types(report)

    def test_identity_field_move_is_breaking(self):
        left = _minimal_ir(clusters={"app.Order": _es_cluster()})
        right = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    fields={"id": _std(), "ref": _std(), "note": _std()},
                    identity_field="ref",
                )
            }
        )
        report = _run(left, right)
        assert report.is_breaking is True
        assert "identity_field_changed" in _types(report)

    def test_dropped_apply_handler_is_breaking(self):
        left = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    apply_handlers={
                        "app.OrderPlaced": "on_placed",
                        "app.OrderPaid": "on_paid",
                    }
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    apply_handlers={"app.OrderPlaced": "on_placed"}
                )
            }
        )
        report = _run(left, right)
        assert report.is_breaking is True
        assert "apply_handler_removed" in _types(report)
        dropped = [
            c
            for c in report.breaking_changes
            if c.change_type == "apply_handler_removed"
        ]
        assert len(dropped) == 1
        assert "app.OrderPaid" in dropped[0].message

    def test_every_dropped_handler_is_reported(self):
        left = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    apply_handlers={
                        "app.OrderPlaced": "on_placed",
                        "app.OrderPaid": "on_paid",
                        "app.OrderShipped": "on_shipped",
                    }
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    apply_handlers={"app.OrderPlaced": "on_placed"}
                )
            }
        )
        report = _run(left, right)
        dropped = [
            c
            for c in report.breaking_changes
            if c.change_type == "apply_handler_removed"
        ]
        assert len(dropped) == 2

    def test_classic_to_event_sourced_is_breaking(self):
        left = _minimal_ir(
            clusters={"app.Order": _make_cluster("Order", fields={"id": _std()})}
        )
        right = _minimal_ir(clusters={"app.Order": _es_cluster(fields={"id": _std()})})
        report = _run(left, right)
        assert report.is_breaking is True
        assert "event_sourcing_changed" in _types(report)

    def test_event_sourced_to_classic_is_breaking(self):
        left = _minimal_ir(clusters={"app.Order": _es_cluster(fields={"id": _std()})})
        right = _minimal_ir(
            clusters={"app.Order": _make_cluster("Order", fields={"id": _std()})}
        )
        report = _run(left, right)
        assert report.is_breaking is True
        assert "event_sourcing_changed" in _types(report)

    def test_storage_mode_flip_reports_once_not_four_times(self):
        # Event sourcing is on for only one side, so no stream exists on both
        # sides to compare. The diff reports only the flip.
        left = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    fields={"id": _std()},
                    apply_handlers={"app.OrderPlaced": "on_placed"},
                )
            }
        )
        right_cluster = _make_cluster("Order", fields={"ref": _std()}, options=None)
        right_cluster["aggregate"]["identity_field"] = "ref"
        right_cluster["aggregate"]["apply_handlers"] = {}
        right = _minimal_ir(clusters={"app.Order": right_cluster})
        report = _run(left, right)
        assert (
            _types(report)
            & {
                "stream_category_changed",
                "identity_field_changed",
                "apply_handler_removed",
            }
            == set()
        )
        assert "event_sourcing_changed" in _types(report)

    def test_hazard_fires_with_no_field_change_at_all(self):
        left = _minimal_ir(clusters={"app.Order": _es_cluster()})
        right = _minimal_ir(
            clusters={"app.Order": _es_cluster(options=_es_options("orders"))}
        )
        report = _run(left, right)
        assert [c.change_type for c in report.breaking_changes] == [
            "stream_category_changed"
        ]

    def test_unchanged_event_sourced_aggregate_has_no_hazard(self):
        left = _minimal_ir(clusters={"app.Order": _es_cluster()})
        right = _minimal_ir(clusters={"app.Order": _es_cluster()})
        report = _run(left, right)
        assert report.is_breaking is False

    def test_added_event_sourced_aggregate_has_no_hazard(self):
        left = _minimal_ir(clusters={})
        right = _minimal_ir(clusters={"app.Order": _es_cluster()})
        report = _run(left, right)
        assert (
            _types(report)
            & {
                "event_sourcing_changed",
                "stream_category_changed",
                "identity_field_changed",
                "apply_handler_removed",
            }
            == set()
        )

    def test_classic_aggregate_stream_category_is_not_a_replay_hazard(self):
        """A classic aggregate on both sides keeps its state in a table, so no replay hazard applies.

        A classic aggregate's event stream is out of scope here.
        """
        left = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    fields={"id": _std()},
                    options=_es_options("order", is_event_sourced=False),
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    fields={"id": _std()},
                    options=_es_options("orders", is_event_sourced=False),
                )
            }
        )
        report = _run(left, right)
        assert report.is_breaking is False

    def test_identity_field_type_change_is_already_reported(self):
        left = _minimal_ir(
            clusters={"app.Order": _es_cluster(fields={"id": _std("Float")})}
        )
        right = _minimal_ir(
            clusters={"app.Order": _es_cluster(fields={"id": _std("Integer")})}
        )
        report = _run(left, right)
        assert report.is_breaking is True
        assert "field_type_changed" in _types(report)
        assert "identity_field_changed" not in _types(report)

    def test_removed_rebuilding_event_is_already_reported(self):
        placed = _make_event(
            "OrderPlaced", "app.OrderPlaced", {"amount": _std("Float")}
        )
        left = _minimal_ir(
            clusters={"app.Order": _es_cluster(events={"app.OrderPlaced": placed})}
        )
        right = _minimal_ir(clusters={"app.Order": _es_cluster(events={})})
        report = _run(left, right)
        assert report.is_breaking is True
        assert "element_removed" in _types(report)

    def test_event_and_its_handler_deleted_together_report_once(self):
        placed = _make_event(
            "OrderPlaced", "app.OrderPlaced", {"amount": _std("Float")}
        )
        left = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    events={"app.OrderPlaced": placed},
                    apply_handlers={"app.OrderPlaced": "on_placed"},
                )
            }
        )
        right = _minimal_ir(
            clusters={"app.Order": _es_cluster(events={}, apply_handlers={})}
        )
        report = _run(left, right)
        assert report.is_breaking is True
        assert "element_removed" in _types(report)
        assert "apply_handler_removed" not in _types(report)

    def test_dropped_handler_for_a_surviving_event_still_reports(self):
        """The event stays in the domain, so losing its handler is a hazard of its own that no other change reports."""
        placed = _make_event(
            "OrderPlaced", "app.OrderPlaced", {"amount": _std("Float")}
        )
        left = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    events={"app.OrderPlaced": placed},
                    apply_handlers={"app.OrderPlaced": "on_placed"},
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    events={"app.OrderPlaced": placed}, apply_handlers={}
                )
            }
        )
        report = _run(left, right)
        assert [c.change_type for c in report.breaking_changes] == [
            "apply_handler_removed"
        ]

    def test_hazards_are_neutral_for_the_avro_verdict(self):
        # A stream move changes where bytes are read from and leaves the bytes
        # alone. A visibility flip is breaking in the report and neutral for Avro
        # in the same way.
        left = _minimal_ir(clusters={"app.Order": _es_cluster()})
        right = _minimal_ir(
            clusters={"app.Order": _es_cluster(options=_es_options("orders"))}
        )
        report = _run(left, right)
        assert report.is_breaking is True
        assert report.avro_verdict == "FULL"


@pytest.mark.no_test_domain
class TestEventSourcedAggregateFieldRemoval:
    """Removing a field from an event-sourced aggregate is safe only when the aggregate declares the name in ``reserved``.

    The declaration does the migration: replay drops assignments to the reserved
    name. Without it, or on a classic aggregate, the removal stays breaking.
    """

    def _safe_types(self, report):
        return {c.change_type for c in report.safe_changes}

    def test_field_removal_with_reserved_is_safe(self):
        left = _minimal_ir(
            clusters={"app.Order": _es_cluster(fields={"id": _std(), "note": _std()})}
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    fields={"id": _std()},
                    options=_es_options(reserved=["note"]),
                )
            }
        )
        report = _run(left, right)
        assert report.is_breaking is False
        assert [c.change_type for c in report.safe_changes] == ["field_removed"]
        assert report.safe_changes[0].mitigated_by == "reserved"

    def test_field_removal_without_reserved_stays_breaking(self):
        left = _minimal_ir(
            clusters={"app.Order": _es_cluster(fields={"id": _std(), "note": _std()})}
        )
        right = _minimal_ir(clusters={"app.Order": _es_cluster(fields={"id": _std()})})
        report = _run(left, right)
        assert report.is_breaking is True
        assert "field_removed" in _types(report)

    def test_classic_aggregate_with_reserved_stays_breaking(self):
        # A classic aggregate keeps its state in a table and has no stream to
        # replay.
        left = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    fields={"id": _std(), "note": _std()},
                    options=_es_options(
                        "order", is_event_sourced=False, reserved=["note"]
                    ),
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    fields={"id": _std()},
                    options=_es_options(
                        "order", is_event_sourced=False, reserved=["note"]
                    ),
                )
            }
        )
        report = _run(left, right)
        assert report.is_breaking is True
        assert "field_removed" in _types(report)

    def test_field_type_change_stays_breaking_even_with_reserved(self):
        """A stored snapshot can survive a type change and skip replay, so a reserved name does not make the type change safe."""
        left = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(fields={"id": _std(), "qty": _std("Float")})
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    fields={"id": _std(), "qty": _std("Integer")},
                    options=_es_options(reserved=["qty"]),
                )
            }
        )
        report = _run(left, right)
        assert report.is_breaking is True
        assert "field_type_changed" in _types(report)

    def test_required_field_add_stays_breaking_even_with_reserved(self):
        """Replay runs no required-field check, so a reserved declaration does not prove a newly required field safe."""
        left = _minimal_ir(clusters={"app.Order": _es_cluster(fields={"id": _std()})})
        right = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    fields={"id": _std(), "owner": _std(required=True)},
                    options=_es_options(reserved=["note"]),
                )
            }
        )
        report = _run(left, right)
        assert report.is_breaking is True
        assert "required_field_added" in _types(report)

    def test_conversion_to_event_sourcing_earns_nothing(self):
        """The aggregate must be event-sourced on both sides.

        The old state is table rows, which replay cannot rebuild.
        """
        left = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order", fields={"id": _std(), "note": _std()}
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    fields={"id": _std()},
                    options=_es_options(reserved=["note"]),
                )
            }
        )
        report = _run(left, right)
        assert report.is_breaking is True
        assert "field_removed" in _types(report)

    def test_conversion_away_from_event_sourcing_earns_nothing(self):
        left = _minimal_ir(
            clusters={"app.Order": _es_cluster(fields={"id": _std(), "note": _std()})}
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    fields={"id": _std()},
                    options=_es_options(
                        "order", is_event_sourced=False, reserved=["note"]
                    ),
                )
            }
        )
        report = _run(left, right)
        assert report.is_breaking is True
        assert "field_removed" in _types(report)

    def test_a_downgraded_removal_cannot_hide_a_moved_stream(self):
        left = _minimal_ir(
            clusters={"app.Order": _es_cluster(fields={"id": _std(), "note": _std()})}
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    fields={"id": _std()},
                    options=_es_options("orders", reserved=["note"]),
                )
            }
        )
        report = _run(left, right)
        assert report.is_breaking is True
        assert [c.change_type for c in report.breaking_changes] == [
            "stream_category_changed"
        ]
        assert [c.change_type for c in report.safe_changes] == ["field_removed"]

    def test_a_downgraded_removal_cannot_hide_a_moved_identity(self):
        left = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    fields={"id": _std(), "ref": _std(), "note": _std()}
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    fields={"id": _std(), "ref": _std()},
                    identity_field="ref",
                    options=_es_options(reserved=["note"]),
                )
            }
        )
        report = _run(left, right)
        assert report.is_breaking is True
        assert "identity_field_changed" in _types(report)
        assert self._safe_types(report) == {"field_removed"}

    def test_a_downgraded_removal_cannot_hide_a_dropped_apply_handler(self):
        left = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    fields={"id": _std(), "note": _std()},
                    apply_handlers={
                        "app.OrderPlaced": "on_placed",
                        "app.OrderPaid": "on_paid",
                    },
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    fields={"id": _std()},
                    apply_handlers={"app.OrderPlaced": "on_placed"},
                    options=_es_options(reserved=["note"]),
                )
            }
        )
        report = _run(left, right)
        assert report.is_breaking is True
        assert "apply_handler_removed" in _types(report)
        assert self._safe_types(report) == {"field_removed"}

    def test_a_removed_aggregate_stays_breaking(self):
        left = _minimal_ir(
            clusters={"app.Order": _es_cluster(options=_es_options(reserved=["note"]))}
        )
        right = _minimal_ir(clusters={})
        report = _run(left, right)
        assert report.is_breaking is True
        assert "element_removed" in _types(report)

    def test_a_child_entity_removal_is_not_covered(self):
        # The downgrade belongs to the aggregate and is keyed by ``element_fqn``.
        # A child entity carries its own fqn and is persisted separately.
        left_cluster = _es_cluster(
            fields={"id": _std()}, options=_es_options(reserved=["note"])
        )
        left_cluster["entities"] = {
            "app.LineItem": _make_entity(
                "LineItem", "app.LineItem", {"sku": _std(), "note": _std()}
            )
        }
        right_cluster = _es_cluster(
            fields={"id": _std()}, options=_es_options(reserved=["note"])
        )
        right_cluster["entities"] = {
            "app.LineItem": _make_entity("LineItem", "app.LineItem", {"sku": _std()})
        }
        left = _minimal_ir(clusters={"app.Order": left_cluster})
        right = _minimal_ir(clusters={"app.Order": right_cluster})
        report = _run(left, right)
        assert report.is_breaking is True
        assert report.breaking_changes[0].element_fqn == "app.LineItem"

    def test_a_child_event_removal_is_not_covered(self):
        left = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    options=_es_options(reserved=["note"]),
                    events={
                        "app.OrderPlaced": _evt("OrderPlaced", 1, {"note": _std()})
                    },
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    options=_es_options(reserved=["note"]),
                    events={"app.OrderPlaced": _evt("OrderPlaced", 1, {})},
                )
            }
        )
        report = _run(left, right)
        assert report.is_breaking is True
        assert report.breaking_changes[0].element_fqn == "app.OrderPlaced"

    def test_only_the_reserved_field_of_two_removed_downgrades(self):
        left = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    fields={"id": _std(), "note": _std(), "memo": _std()}
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    fields={"id": _std()},
                    options=_es_options(reserved=["note"]),
                )
            }
        )
        report = _run(left, right)
        assert report.is_breaking is True
        breaking = report.breaking_changes
        assert [c.change_type for c in breaking] == ["field_removed"]
        assert breaking[0].field_name == "memo"
        assert [c.field_name for c in report.safe_changes] == ["note"]
        assert report.safe_changes[0].mitigated_by == "reserved"


# When a name leaves an event-sourced aggregate's ``reserved``, the earlier
# removal of that field is breaking again. The diff that removed the field
# reported the removal. This class covers the only report of the dropped
# reservation.
@pytest.mark.no_test_domain
class TestReservationRemoved:
    def test_dropping_a_reservation_is_breaking(self):
        left = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    fields={"id": _std()}, options=_es_options(reserved=["note"])
                )
            }
        )
        right = _minimal_ir(clusters={"app.Order": _es_cluster(fields={"id": _std()})})
        report = _run(left, right)
        assert report.is_breaking is True
        assert [c.change_type for c in report.breaking_changes] == [
            "reservation_removed"
        ]
        change = report.breaking_changes[0]
        assert change.element_fqn == "app.Order"
        assert change.field_name == "note"
        assert "no longer reserves 'note'" in change.message
        assert "a list call that changes it" in change.message

    def test_keeping_the_reservation_reports_nothing(self):
        left = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    fields={"id": _std()}, options=_es_options(reserved=["note"])
                )
            }
        )
        report = _run(left, left)
        assert report.is_breaking is False
        assert "reservation_removed" not in _types(report)

    def test_only_the_dropped_name_is_reported(self):
        left = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    fields={"id": _std()},
                    options=_es_options(reserved=["memo", "note"]),
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    fields={"id": _std()}, options=_es_options(reserved=["note"])
                )
            }
        )
        report = _run(left, right)
        assert [c.field_name for c in report.breaking_changes] == ["memo"]

    def test_adding_a_reservation_reports_nothing(self):
        # Adding a name to ``reserved`` is the declaration itself. The diff reports
        # it only through the field removal that it makes safe.
        left = _minimal_ir(clusters={"app.Order": _es_cluster(fields={"id": _std()})})
        right = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    fields={"id": _std()}, options=_es_options(reserved=["note"])
                )
            }
        )
        report = _run(left, right)
        assert report.is_breaking is False
        assert "reservation_removed" not in _types(report)

    def test_a_classic_aggregate_dropping_a_reservation_reports_nothing(self):
        """Nothing replays a classic aggregate, so its reserved names carry no replay meaning to take back."""
        left = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    fields={"id": _std()},
                    options=_es_options(
                        "order", is_event_sourced=False, reserved=["note"]
                    ),
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    fields={"id": _std()},
                    options=_es_options("order", is_event_sourced=False),
                )
            }
        )
        report = _run(left, right)
        assert report.is_breaking is False
        assert "reservation_removed" not in _types(report)

    def test_a_removed_aggregate_reports_only_its_removal(self):
        left = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    fields={"id": _std()}, options=_es_options(reserved=["note"])
                )
            }
        )
        right = _minimal_ir(clusters={})
        report = _run(left, right)
        assert [c.change_type for c in report.breaking_changes] == ["element_removed"]

    def test_dropping_a_reservation_leaves_the_avro_verdict_full(self):
        """A replay hazard moves no payload bytes, so it is neutral for Avro decode and breaking in the report."""
        left = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    fields={"id": _std()}, options=_es_options(reserved=["note"])
                )
            }
        )
        right = _minimal_ir(clusters={"app.Order": _es_cluster(fields={"id": _std()})})
        report = _run(left, right)
        assert report.is_breaking is True
        assert report.avro_verdict == "FULL"

    def test_a_removal_earned_in_the_same_diff_is_not_double_reported(self):
        left = _minimal_ir(
            clusters={"app.Order": _es_cluster(fields={"id": _std(), "note": _std()})}
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _es_cluster(
                    fields={"id": _std()}, options=_es_options(reserved=["note"])
                )
            }
        )
        report = _run(left, right)
        assert report.is_breaking is False
        assert [c.change_type for c in report.safe_changes] == ["field_removed"]


class TestClassifyTypeStringChanged:
    def test_type_string_change_in_event_is_breaking(self):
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
        report = _run(left, right)
        assert report.is_breaking is True
        change = report.breaking_changes[0]
        assert change.change_type == "type_string_changed"
        assert change.element_fqn == "app.OrderPlaced"
        assert "v1" in change.message
        assert "v2" in change.message

    def test_type_string_change_in_aggregate_is_breaking(self):
        left_cluster = _make_cluster("Order")
        right_cluster = copy.deepcopy(left_cluster)
        right_cluster["aggregate"]["__type__"] = "Test.Order.v2"
        left_cluster["aggregate"]["__type__"] = "Test.Order.v1"

        left = _minimal_ir(clusters={"app.Order": left_cluster})
        right = _minimal_ir(clusters={"app.Order": right_cluster})
        report = _run(left, right)
        assert report.is_breaking is True
        assert any(
            c.change_type == "type_string_changed" for c in report.breaking_changes
        )


class TestClassifyVisibilityChanged:
    def test_public_to_internal_is_breaking(self):
        left_event = _make_event("OrderPlaced", "app.OrderPlaced", published=True)
        right_event = _make_event("OrderPlaced", "app.OrderPlaced")
        # With no `published` key, the right event is internal.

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
        report = _run(left, right)
        assert report.is_breaking is True
        change = report.breaking_changes[0]
        assert change.change_type == "visibility_public_to_internal"
        assert change.element_fqn == "app.OrderPlaced"

    def test_internal_to_public_is_safe(self):
        left_event = _make_event("OrderPlaced", "app.OrderPlaced")
        right_event = _make_event("OrderPlaced", "app.OrderPlaced", published=True)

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
        report = _run(left, right)
        assert report.is_breaking is False
        change = report.safe_changes[0]
        assert change.change_type == "visibility_internal_to_public"
        assert change.element_fqn == "app.OrderPlaced"


class TestClassifyEventChanges:
    def test_added_event_is_safe(self):
        event = _make_event("OrderShipped", "app.OrderShipped")
        left = _minimal_ir(clusters={"app.Order": _make_cluster("Order")})
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster("Order", events={"app.OrderShipped": event})
            }
        )
        report = _run(left, right)
        assert report.is_breaking is False
        change = report.safe_changes[0]
        assert change.change_type == "element_added"
        assert change.element_fqn == "app.OrderShipped"

    def test_removed_event_is_breaking(self):
        event = _make_event("OrderPlaced", "app.OrderPlaced")
        left = _minimal_ir(
            clusters={
                "app.Order": _make_cluster("Order", events={"app.OrderPlaced": event})
            }
        )
        right = _minimal_ir(clusters={"app.Order": _make_cluster("Order")})
        report = _run(left, right)
        assert report.is_breaking is True
        change = report.breaking_changes[0]
        assert change.change_type == "element_removed"
        assert change.element_fqn == "app.OrderPlaced"

    def test_removed_field_from_event_is_breaking(self):
        left_event = _make_event(
            "OrderPlaced",
            "app.OrderPlaced",
            fields={"amount": {"kind": "standard", "type": "Float"}},
        )
        right_event = _make_event("OrderPlaced", "app.OrderPlaced", fields={})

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
        report = _run(left, right)
        assert report.is_breaking is True
        change = report.breaking_changes[0]
        assert change.change_type == "field_removed"
        assert "amount" in change.message

    def test_added_optional_field_to_event_is_safe(self):
        left_event = _make_event("OrderPlaced", "app.OrderPlaced", fields={})
        right_event = _make_event(
            "OrderPlaced",
            "app.OrderPlaced",
            fields={"note": {"kind": "standard", "type": "String"}},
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
        report = _run(left, right)
        assert report.is_breaking is False
        assert any(c.change_type == "optional_field_added" for c in report.safe_changes)

    def test_event_field_type_change_is_breaking(self):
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
        report = _run(left, right)
        assert report.is_breaking is True
        change = report.breaking_changes[0]
        assert change.change_type == "field_type_changed"


class TestClassifyCommandChanges:
    def test_added_command_is_safe(self):
        cmd = _make_command("CancelOrder", "app.CancelOrder")
        left = _minimal_ir(clusters={"app.Order": _make_cluster("Order")})
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster("Order", commands={"app.CancelOrder": cmd})
            }
        )
        report = _run(left, right)
        assert report.is_breaking is False
        change = report.safe_changes[0]
        assert change.change_type == "element_added"
        assert change.element_fqn == "app.CancelOrder"

    def test_removed_command_is_breaking(self):
        cmd = _make_command("PlaceOrder", "app.PlaceOrder")
        left = _minimal_ir(
            clusters={
                "app.Order": _make_cluster("Order", commands={"app.PlaceOrder": cmd})
            }
        )
        right = _minimal_ir(clusters={"app.Order": _make_cluster("Order")})
        report = _run(left, right)
        assert report.is_breaking is True
        change = report.breaking_changes[0]
        assert change.change_type == "element_removed"
        assert change.element_fqn == "app.PlaceOrder"

    def test_required_field_added_to_command_is_breaking(self):
        left_cmd = _make_command("PlaceOrder", "app.PlaceOrder", fields={})
        right_cmd = _make_command(
            "PlaceOrder",
            "app.PlaceOrder",
            fields={
                "quantity": {"kind": "standard", "type": "Integer", "required": True}
            },
        )

        left = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order", commands={"app.PlaceOrder": left_cmd}
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order", commands={"app.PlaceOrder": right_cmd}
                )
            }
        )
        report = _run(left, right)
        assert report.is_breaking is True
        change = report.breaking_changes[0]
        assert change.change_type == "required_field_added"
        assert "quantity" in change.message


class TestClassifyEntityChanges:
    def test_added_entity_is_safe(self):
        entity = _make_entity("OrderLine", "app.OrderLine")
        left = _minimal_ir(clusters={"app.Order": _make_cluster("Order")})
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster("Order", entities={"app.OrderLine": entity})
            }
        )
        report = _run(left, right)
        assert report.is_breaking is False
        change = report.safe_changes[0]
        assert change.change_type == "element_added"
        assert change.element_fqn == "app.OrderLine"

    def test_removed_entity_is_breaking(self):
        entity = _make_entity("OrderLine", "app.OrderLine")
        left = _minimal_ir(
            clusters={
                "app.Order": _make_cluster("Order", entities={"app.OrderLine": entity})
            }
        )
        right = _minimal_ir(clusters={"app.Order": _make_cluster("Order")})
        report = _run(left, right)
        assert report.is_breaking is True
        change = report.breaking_changes[0]
        assert change.change_type == "element_removed"
        assert change.element_fqn == "app.OrderLine"

    def test_field_removed_from_entity_is_breaking(self):
        left_entity = _make_entity(
            "OrderLine",
            "app.OrderLine",
            fields={
                "sku": {"kind": "standard", "type": "String"},
                "qty": {"kind": "standard", "type": "Integer"},
            },
        )
        right_entity = _make_entity(
            "OrderLine",
            "app.OrderLine",
            fields={"sku": {"kind": "standard", "type": "String"}},
        )

        left = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order", entities={"app.OrderLine": left_entity}
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order", entities={"app.OrderLine": right_entity}
                )
            }
        )
        report = _run(left, right)
        assert report.is_breaking is True
        change = report.breaking_changes[0]
        assert change.change_type == "field_removed"
        assert "qty" in change.message


class TestClassifyValueObjectChanges:
    def test_added_value_object_is_safe(self):
        vo = {
            "element_type": "VALUE_OBJECT",
            "fields": {},
            "fqn": "app.Address",
            "module": "app",
            "name": "Address",
        }
        left = _minimal_ir(clusters={"app.Order": _make_cluster("Order")})
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster("Order", value_objects={"app.Address": vo})
            }
        )
        report = _run(left, right)
        assert report.is_breaking is False
        change = report.safe_changes[0]
        assert change.change_type == "element_added"

    def test_removed_value_object_is_breaking(self):
        vo = {
            "element_type": "VALUE_OBJECT",
            "fields": {"city": {"kind": "standard", "type": "String"}},
            "fqn": "app.Address",
            "module": "app",
            "name": "Address",
        }
        left = _minimal_ir(
            clusters={
                "app.Order": _make_cluster("Order", value_objects={"app.Address": vo})
            }
        )
        right = _minimal_ir(clusters={"app.Order": _make_cluster("Order")})
        report = _run(left, right)
        assert report.is_breaking is True
        change = report.breaking_changes[0]
        assert change.change_type == "element_removed"
        assert change.element_fqn == "app.Address"


class TestClassifyDatabaseModelChanges:
    def _make_db_model(self, name: str, fqn: str, fields: dict | None = None) -> dict:
        return {
            "element_type": "DATABASE_MODEL",
            "fields": fields or {},
            "fqn": fqn,
            "module": "app",
            "name": name,
            "part_of": "app.Order",
        }

    def test_added_database_model_is_safe(self):
        model = self._make_db_model("OrderModel", "app.OrderModel")
        left = _minimal_ir(clusters={"app.Order": _make_cluster("Order")})
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order", database_models={"app.OrderModel": model}
                )
            }
        )
        report = _run(left, right)
        assert report.is_breaking is False
        change = report.safe_changes[0]
        assert change.change_type == "element_added"

    def test_removed_database_model_is_breaking(self):
        model = self._make_db_model("OrderModel", "app.OrderModel")
        left = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order", database_models={"app.OrderModel": model}
                )
            }
        )
        right = _minimal_ir(clusters={"app.Order": _make_cluster("Order")})
        report = _run(left, right)
        assert report.is_breaking is True
        change = report.breaking_changes[0]
        assert change.change_type == "element_removed"

    def test_removed_field_from_database_model_is_breaking(self):
        left_model = self._make_db_model(
            "OrderModel",
            "app.OrderModel",
            fields={
                "total": {"kind": "standard", "type": "Float"},
                "tax": {"kind": "standard", "type": "Float"},
            },
        )
        right_model = self._make_db_model(
            "OrderModel",
            "app.OrderModel",
            fields={"total": {"kind": "standard", "type": "Float"}},
        )
        left = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order", database_models={"app.OrderModel": left_model}
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order", database_models={"app.OrderModel": right_model}
                )
            }
        )
        report = _run(left, right)
        assert report.is_breaking is True
        change = report.breaking_changes[0]
        assert change.change_type == "field_removed"
        assert "tax" in change.message


class TestClassifyProjectionChanges:
    def test_added_projection_is_safe(self):
        left = _minimal_ir()
        right = _minimal_ir(
            projections={"app.Dashboard": _make_projection_group("Dashboard")}
        )
        report = _run(left, right)
        assert report.is_breaking is False
        change = report.safe_changes[0]
        assert change.change_type == "element_added"
        assert change.element_fqn == "app.Dashboard"

    def test_removed_projection_is_breaking(self):
        left = _minimal_ir(
            projections={"app.Dashboard": _make_projection_group("Dashboard")}
        )
        right = _minimal_ir()
        report = _run(left, right)
        assert report.is_breaking is True
        change = report.breaking_changes[0]
        assert change.change_type == "element_removed"
        assert change.element_fqn == "app.Dashboard"

    def test_removed_field_from_projection_is_breaking(self):
        left_proj = _make_projection_group(
            "Dashboard",
            fields={
                "total": {"kind": "standard", "type": "Float"},
                "count": {"kind": "standard", "type": "Integer"},
            },
        )
        right_proj = _make_projection_group(
            "Dashboard",
            fields={"total": {"kind": "standard", "type": "Float"}},
        )
        left = _minimal_ir(projections={"app.Dashboard": left_proj})
        right = _minimal_ir(projections={"app.Dashboard": right_proj})
        report = _run(left, right)
        assert report.is_breaking is True
        change = report.breaking_changes[0]
        assert change.change_type == "field_removed"
        assert "count" in change.message

    def test_added_optional_field_to_projection_is_safe(self):
        left_proj = _make_projection_group("Dashboard", fields={})
        right_proj = _make_projection_group(
            "Dashboard",
            fields={"summary": {"kind": "standard", "type": "String"}},
        )
        left = _minimal_ir(projections={"app.Dashboard": left_proj})
        right = _minimal_ir(projections={"app.Dashboard": right_proj})
        report = _run(left, right)
        assert report.is_breaking is False
        change = report.safe_changes[0]
        assert change.change_type == "optional_field_added"

    def test_projection_field_type_change_is_breaking(self):
        left_proj = _make_projection_group(
            "Dashboard",
            fields={"total": {"kind": "standard", "type": "Float"}},
        )
        right_proj = _make_projection_group(
            "Dashboard",
            fields={"total": {"kind": "standard", "type": "Integer"}},
        )
        left = _minimal_ir(projections={"app.Dashboard": left_proj})
        right = _minimal_ir(projections={"app.Dashboard": right_proj})
        report = _run(left, right)
        assert report.is_breaking is True
        change = report.breaking_changes[0]
        assert change.change_type == "field_type_changed"

    def test_removed_projection_database_model_is_breaking(self):
        # Removing the model restores the derived table name.
        model = {
            "element_type": "DATABASE_MODEL",
            "fqn": "app.DashboardModel",
            "module": "app",
            "name": "DashboardModel",
            "part_of": "app.Dashboard",
            "schema_name": "dashboards",
        }
        left_group = _make_projection_group(
            "Dashboard", database_models={"app.DashboardModel": model}
        )
        right_group = _make_projection_group("Dashboard")
        left = _minimal_ir(projections={"app.Dashboard": left_group})
        right = _minimal_ir(projections={"app.Dashboard": right_group})
        report = _run(left, right)
        assert report.is_breaking is True
        change = report.breaking_changes[0]
        assert change.change_type == "element_removed"
        assert change.element_fqn == "app.DashboardModel"
        assert change.message == "DATABASE_MODEL 'app.DashboardModel' was removed"

    def test_added_projection_database_model_is_safe(self):
        model = {
            "element_type": "DATABASE_MODEL",
            "fqn": "app.DashboardModel",
            "module": "app",
            "name": "DashboardModel",
            "part_of": "app.Dashboard",
        }
        left_group = _make_projection_group("Dashboard")
        right_group = _make_projection_group(
            "Dashboard", database_models={"app.DashboardModel": model}
        )
        left = _minimal_ir(projections={"app.Dashboard": left_group})
        right = _minimal_ir(projections={"app.Dashboard": right_group})
        report = _run(left, right)
        assert report.is_breaking is False
        change = report.safe_changes[0]
        assert change.change_type == "element_added"
        assert change.element_fqn == "app.DashboardModel"

    def test_projection_group_change_with_only_projector_added_not_classified(self):
        projector = {
            "element_type": "PROJECTOR",
            "fqn": "app.DashProjector",
            "handlers": {},
            "module": "app",
            "name": "DashProjector",
        }
        left_group = _make_projection_group("Dashboard")
        right_group = _make_projection_group(
            "Dashboard", projectors={"app.DashProjector": projector}
        )
        left = _minimal_ir(projections={"app.Dashboard": left_group})
        right = _minimal_ir(projections={"app.Dashboard": right_group})
        report = _run(left, right)
        # Projectors are runtime wiring and hold no persisted schema.
        assert report.breaking_changes == []
        assert report.safe_changes == []


# Command handlers, event handlers, repositories, application services and flows
# hold no persisted schema.
class TestClassifyNonPersistedSectionsIgnored:
    def test_command_handler_changes_not_classified(self):
        cmd_handler = {
            "element_type": "COMMAND_HANDLER",
            "fqn": "app.OrderHandler",
            "handlers": {"Test.PlaceOrder.v1": ["handle"]},
            "module": "app",
            "name": "OrderHandler",
            "part_of": "app.Order",
        }
        left = _minimal_ir(clusters={"app.Order": _make_cluster("Order")})
        right_cluster = _make_cluster("Order")
        right_cluster["command_handlers"] = {"app.OrderHandler": cmd_handler}
        right = _minimal_ir(clusters={"app.Order": right_cluster})
        report = _run(left, right)
        assert report.breaking_changes == []
        assert report.safe_changes == []

    def test_flow_subscriber_changes_not_classified(self):
        left = _minimal_ir()
        right = _minimal_ir(
            flows={
                "domain_services": {},
                "process_managers": {},
                "subscribers": {
                    "app.PaySub": {
                        "element_type": "SUBSCRIBER",
                        "fqn": "app.PaySub",
                        "module": "app",
                        "name": "PaySub",
                    }
                },
            }
        )
        report = _run(left, right)
        assert report.breaking_changes == []
        assert report.safe_changes == []


class TestClassifyMultipleChanges:
    def test_mixed_breaking_and_safe_changes(self):
        left = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    fields={
                        "name": {"kind": "standard", "type": "String"},
                        "old_field": {"kind": "standard", "type": "String"},
                    },
                ),
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    fields={
                        "name": {"kind": "standard", "type": "String"},
                        # Dropping old_field is breaking, and adding new_optional
                        # is safe.
                        "new_optional": {"kind": "standard", "type": "String"},
                    },
                ),
                # A new cluster is safe.
                "app.Product": _make_cluster("Product"),
            }
        )
        report = _run(left, right)
        assert report.is_breaking is True
        breaking_types = {c.change_type for c in report.breaking_changes}
        safe_types = {c.change_type for c in report.safe_changes}
        assert "field_removed" in breaking_types
        assert "optional_field_added" in safe_types
        assert "element_added" in safe_types

    def test_multiple_field_removals_all_reported(self):
        left = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    fields={
                        "a": {"kind": "standard", "type": "String"},
                        "b": {"kind": "standard", "type": "String"},
                        "c": {"kind": "standard", "type": "String"},
                    },
                )
            }
        )
        right = _minimal_ir(clusters={"app.Order": _make_cluster("Order", fields={})})
        report = _run(left, right)
        assert len(report.breaking_changes) == 3
        removed_fields = {c.message for c in report.breaking_changes}
        assert any("'a'" in m for m in removed_fields)
        assert any("'b'" in m for m in removed_fields)
        assert any("'c'" in m for m in removed_fields)


@pytest.mark.no_test_domain
class TestClassifyWithRealDomains:
    def test_classify_identical_domain_is_empty(self):
        from protean.ir.builder import IRBuilder

        from .elements import build_cluster_test_domain

        domain = build_cluster_test_domain()
        ir = IRBuilder(domain).build()
        diff = diff_ir(ir, copy.deepcopy(ir))
        report = classify_changes(diff, ir, ir)
        assert report.breaking_changes == []
        assert report.safe_changes == []
        assert report.is_breaking is False


def _fld(type_name: str = "String", **extra: object) -> dict:
    return {"kind": "standard", "type": type_name, **extra}


@pytest.mark.no_test_domain
class TestAvroVerdict:
    def _agg(self, fields: dict) -> dict:
        return _minimal_ir(
            clusters={"app.Order": _make_cluster("Order", fields=fields)}
        )

    def test_no_changes_is_full(self):
        ir = self._agg({"id": _fld("Identifier")})
        assert _run(ir, ir).avro_verdict == "FULL"

    def test_add_optional_is_full(self):
        report = _run(self._agg({}), self._agg({"note": _fld("String")}))
        assert report.avro_verdict == "FULL"

    def test_add_required_with_default_is_full(self):
        report = _run(
            self._agg({}),
            self._agg({"status": _fld("String", required=True, default="pending")}),
        )
        assert report.avro_verdict == "FULL"

    def test_add_required_no_default_is_forward_not_backward(self):
        report = _run(
            self._agg({}), self._agg({"amount": _fld("Float", required=True)})
        )
        assert report.avro_verdict == "FORWARD"

    def test_remove_required_field_is_backward_not_forward(self):
        report = _run(
            self._agg({"amount": _fld("Float", required=True)}), self._agg({})
        )
        assert report.avro_verdict == "BACKWARD"

    def test_remove_optional_field_is_full(self):
        report = _run(self._agg({"note": _fld("String")}), self._agg({}))
        assert report.avro_verdict == "FULL"

    def test_type_change_is_none(self):
        report = _run(
            self._agg({"amount": _fld("Integer", required=True)}),
            self._agg({"amount": _fld("Float", required=True)}),
        )
        assert report.avro_verdict == "NONE"

    def test_element_removed_is_none(self):
        left = _minimal_ir(clusters={"app.Order": _make_cluster("Order")})
        right = _minimal_ir()
        assert _run(left, right).avro_verdict == "NONE"

    def test_required_rename_is_backward(self):
        # The emitted Avro alias makes the rename backward-compatible. New data
        # lacks the required old name, so an old reader fails and the rename is
        # not forward-compatible.
        report = _run(
            self._agg({"old_name": _fld("String", required=True)}),
            self._agg(
                {"new_name": _fld("String", required=True, renamed_from=["old_name"])}
            ),
        )
        assert report.avro_verdict == "BACKWARD"

    def test_optional_rename_is_full(self):
        report = _run(
            self._agg({"old_name": _fld("String")}),
            self._agg({"new_name": _fld("String", renamed_from=["old_name"])}),
        )
        assert report.avro_verdict == "FULL"

    def test_add_required_with_callable_default_is_forward_not_backward(self):
        # A callable default cannot be emitted as a static Avro default, so a new
        # reader has no value for old data and the verdict is not BACKWARD.
        report = _run(
            self._agg({}),
            self._agg({"seq": _fld("Auto", required=True, default="<callable>")}),
        )
        assert report.avro_verdict == "FORWARD"

    def test_remove_required_with_static_default_is_full(self):
        report = _run(
            self._agg({"amount": _fld("Float", required=True, default=0.0)}),
            self._agg({}),
        )
        assert report.avro_verdict == "FULL"

    def test_remove_required_with_callable_default_is_backward(self):
        report = _run(
            self._agg({"seq": _fld("Auto", required=True, default="<callable>")}),
            self._agg({}),
        )
        assert report.avro_verdict == "BACKWARD"

    @pytest.mark.parametrize(
        ("default", "verdict"), [("1.5", "FULL"), ("1.25", "FORWARD")]
    )
    def test_add_required_decimal_follows_the_emitted_default(self, default, verdict):
        # A default a ``decimal(5, 1)`` cannot hold is left off the schema, so
        # a new reader has no value for old data.
        field = _fld("Decimal", required=True, precision=5, scale=1, default=default)
        report = _run(self._agg({}), self._agg({"price": field}))
        assert report.avro_verdict == verdict

    def test_remove_required_decimal_with_unemitted_default_is_backward(self):
        field = _fld("Decimal", required=True, precision=5, scale=1, default="1.25")
        report = _run(self._agg({"price": field}), self._agg({}))
        assert report.avro_verdict == "BACKWARD"

    def test_remove_identifier_field_is_backward(self):
        # Avro encodes identifier fields as required, so removing one is not
        # forward-safe even though the IR spec carries no `required` flag.
        report = _run(
            self._agg({"code": _fld("Identifier", identifier=True)}),
            self._agg({}),
        )
        assert report.avro_verdict == "BACKWARD"

    def test_backward_only_and_forward_only_intersect_to_none(self):
        # Removing a required field gives BACKWARD and adding one with no default
        # gives FORWARD, so together they give NONE.
        report = _run(
            self._agg({"amount": _fld("Float", required=True)}),
            self._agg({"qty": _fld("Integer", required=True)}),
        )
        assert report.avro_verdict == "NONE"

    def test_per_element_verdicts(self):
        left = _minimal_ir(
            clusters={
                "app.A": _make_cluster("A", fields={"x": _fld("Float", required=True)}),
                "app.B": _make_cluster("B", fields={}),
            }
        )
        right = _minimal_ir(
            clusters={
                # Removing a required field gives BACKWARD.
                "app.A": _make_cluster("A", fields={}),
                # Adding a required field with no default gives FORWARD.
                "app.B": _make_cluster(
                    "B", fields={"y": _fld("Integer", required=True)}
                ),
            }
        )
        report = _run(left, right)
        by_element = report.avro_verdicts_by_element()
        assert by_element["app.A"] == "BACKWARD"
        assert by_element["app.B"] == "FORWARD"
        # The domain-wide verdict is the intersection.
        assert report.avro_verdict == "NONE"

    def test_intersection_across_changes(self):
        # Adding an optional field gives FULL and removing a required one gives
        # BACKWARD, so the result is BACKWARD.
        report = _run(
            self._agg({"amount": _fld("Float", required=True)}),
            self._agg({"note": _fld("String")}),
        )
        assert report.avro_verdict == "BACKWARD"

    def test_visibility_flip_is_avro_neutral_but_still_breaking(self):
        left = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    events={
                        "app.OrderPlaced": _make_event(
                            "OrderPlaced", "app.OrderPlaced", published=True
                        )
                    },
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    events={
                        "app.OrderPlaced": _make_event("OrderPlaced", "app.OrderPlaced")
                    },
                )
            }
        )
        report = _run(left, right)
        # A public to internal flip is breaking. It changes the publication
        # contract and leaves the payload bytes alone, so it is Avro-neutral.
        assert report.is_breaking is True
        assert report.avro_verdict == "FULL"

    def test_upcaster_mitigated_change_is_backward(self):
        left = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    events={
                        "app.OrderPlaced": _make_event(
                            "OrderPlaced",
                            "app.OrderPlaced",
                            fields={"a": _fld("Integer", required=True)},
                        )
                    },
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    events={
                        "app.OrderPlaced": _make_event(
                            "OrderPlaced",
                            "app.OrderPlaced",
                            fields={"a": _fld("Float", required=True)},
                            __version__=2,
                            __type__="Test.OrderPlaced.v2",
                        )
                    },
                )
            },
            upcasters={"OrderPlaced": [{"from_version": 1, "to_version": 2}]},
        )
        report = _run(left, right)
        # The upcaster covers v1 to v2, so the type change is backward-safe at
        # read time and the verdict is BACKWARD instead of NONE.
        assert report.avro_verdict == "BACKWARD"
        assert any(c.mitigated_by for c in report.safe_changes)

    def test_direction_breaks_explain_a_non_full_verdict(self):
        report = _run(
            self._agg({"amount": _fld("Float", required=True)}), self._agg({})
        )
        breaks = report.avro_direction_breaks()
        assert len(breaks) == 1
        direction, change = breaks[0]
        assert direction == "FORWARD"
        assert change.change_type == "field_removed"


# A schema registry enforces Avro resolution on the schema that
# `generators/avro.py` emits. These tests check the verdict against fastavro's
# resolution of that schema.
@pytest.mark.no_test_domain
class TestVerdictMatchesFastavro:
    def _avsc(self, fields: dict) -> dict:
        from protean.ir.generators.avro import generate_avro_schema

        return generate_avro_schema(
            {"element_type": "EVENT", "name": "E", "fqn": "app.E", "fields": fields}
        )

    def _resolves(self, writer_fields: dict, reader_fields: dict, record: dict) -> bool:
        """Return whether a record written with *writer_fields* decodes under *reader_fields*."""
        import io

        fastavro = pytest.importorskip("fastavro")
        writer = fastavro.parse_schema(self._avsc(writer_fields))
        reader = fastavro.parse_schema(self._avsc(reader_fields))
        buf = io.BytesIO()
        fastavro.schemaless_writer(buf, writer, record)
        buf.seek(0)
        try:
            fastavro.schemaless_reader(buf, writer, reader)
            return True
        except Exception:
            return False

    def _agg(self, fields: dict) -> dict:
        return _minimal_ir(
            clusters={"app.Order": _make_cluster("Order", fields=fields)}
        )

    def test_required_rename_backward_matches_fastavro(self):
        old = {"old_name": _fld("String", required=True)}
        new = {"new_name": _fld("String", required=True, renamed_from=["old_name"])}
        assert _run(self._agg(old), self._agg(new)).avro_verdict == "BACKWARD"
        # BACKWARD: a reader on the new schema decodes old data through the alias.
        assert self._resolves(old, new, {"old_name": "x"}) is True
        # Not FORWARD: a reader on the old schema cannot decode new data.
        assert self._resolves(new, old, {"new_name": "x"}) is False

    def test_add_optional_full_matches_fastavro(self):
        old = {"a": _fld("String", required=True)}
        note = _fld("String", nullable=True)
        new = {"a": _fld("String", required=True), "note": note}
        assert _run(self._agg(old), self._agg(new)).avro_verdict == "FULL"
        # The first call checks backward resolution and the second forward.
        assert self._resolves(old, new, {"a": "x"}) is True
        assert self._resolves(new, old, {"a": "x", "note": None}) is True

    def test_add_required_no_default_not_backward_matches_fastavro(self):
        old = {"a": _fld("String", required=True)}
        new = {
            "a": _fld("String", required=True),
            "amount": _fld("Float", required=True),
        }
        assert _run(self._agg(old), self._agg(new)).avro_verdict == "FORWARD"
        # Not BACKWARD: the new reader needs `amount`, which old data lacks.
        assert self._resolves(old, new, {"a": "x"}) is False

    def test_add_required_decimal_with_unemitted_default_matches_fastavro(self):
        old = {"a": _fld("String", required=True)}
        new = {
            "a": _fld("String", required=True),
            "price": _fld(
                "Decimal", required=True, precision=5, scale=1, default="1.25"
            ),
        }
        assert _run(self._agg(old), self._agg(new)).avro_verdict == "FORWARD"
        assert self._resolves(old, new, {"a": "x"}) is False


@pytest.mark.no_test_domain
class TestSharedTypeMoves:
    @pytest.mark.parametrize(
        "bare, moved",
        [
            (
                (str, lambda: field(max_length=8)),
                (shared.OrderId, None),
            ),
            (
                (str, lambda: auto(identifier=True)),
                (shared.BareId, lambda: auto(identifier=True)),
            ),
        ],
        ids=["bounded text", "auto identifier"],
    )
    def test_a_move_between_equal_forms_is_not_breaking(self, bare, moved):
        left, right = shared.order_ir(*bare), shared.order_ir(*moved)
        assert "shared_type" in shared.value_field(right)
        for old, new in ((left, right), (right, left)):
            report = _run(old, new)
            assert report.is_breaking is False
            assert report.breaking_changes == []

    def test_a_base_type_change_inside_the_shared_type_is_breaking(self):
        left = shared.order_ir(shared.OrderId)
        right = copy.deepcopy(left)
        entry = right["shared_types"][shared.fqn(shared.OrderId)]
        entry["type"] = "Integer"
        del entry["max_length"]
        report = _run(left, right)
        assert report.is_breaking is True
        assert any("value" in change.message for change in report.breaking_changes)


TIGHTENED = ("breaking", "field_check_tightened")
LOOSENED = ("safe", "field_check_loosened")
VALIDATOR_CHANGED = ("breaking", "field_validator_changed")

HASH_A = "sha256:" + "a" * 64
HASH_B = "sha256:" + "b" * 64


def _entries(report: CompatibilityReport) -> list[tuple[str, str]]:
    """Return the severity and type of every entry, the breaking ones first."""
    return [
        (c.severity, c.change_type)
        for c in report.breaking_changes + report.safe_changes
    ]


def _with_element(element_type: str, fields: dict, **ir: object) -> dict:
    """Return an IR whose one element with fields is an *element_type*."""
    if element_type == "AGGREGATE":
        return _with_order(fields, **ir)
    if element_type == "PROJECTION":
        group = _make_projection_group("Summary", fields=fields)
        return _minimal_ir(projections={"app.Summary": group}, **ir)
    section = {
        "ENTITY": "entities",
        "VALUE_OBJECT": "value_objects",
        "COMMAND": "commands",
        "EVENT": "events",
        "DATABASE_MODEL": "database_models",
    }[element_type]
    entry = {**_make_entity("Thing", "app.Thing", fields), "element_type": element_type}
    cluster = _make_cluster("Order", **{section: {"app.Thing": entry}})
    return _minimal_ir(clusters={"app.Order": cluster}, **ir)


class TestClassifyFieldChecks:
    """A stricter check can refuse stored data, and a looser one cannot."""

    @pytest.mark.parametrize("element_type", ["AGGREGATE", "ENTITY"])
    @pytest.mark.parametrize(
        ("type_name", "loose", "strict"),
        [
            ("String", {"max_length": 100}, {"max_length": 50}),
            ("String", {}, {"max_length": 50}),
            ("String", {"min_length": 1}, {"min_length": 3}),
            ("String", {}, {"min_length": 3}),
            ("List", {"max_length": 5}, {"max_length": 3}),
            ("Integer", {"min_value": 1}, {"min_value": 5}),
            ("Integer", {}, {"min_value": 5}),
            ("Integer", {"max_value": 10}, {"max_value": 9}),
            ("Integer", {}, {"max_value": 10}),
            ("Integer", {"greater_than": 0}, {"greater_than": 1}),
            ("Integer", {}, {"greater_than": 0}),
            ("Integer", {"less_than": 100}, {"less_than": 50}),
            ("Integer", {}, {"less_than": 50}),
            ("Integer", {"min_value": 0}, {"greater_than": 0}),
            ("Integer", {"max_value": 9}, {"less_than": 9}),
            ("Decimal", {"min_value": "9.75"}, {"min_value": "10.5"}),
            ("String", {}, {"pattern": "[a-z]+"}),
            ("String", {"choices": ["a", "b"]}, {"choices": ["a"]}),
            ("String", {}, {"choices": ["a"]}),
            ("String", {}, {"unique": True}),
        ],
    )
    def test_each_option_in_both_directions(
        self, element_type, type_name, loose, strict
    ):
        left = _with_element(element_type, {"code": _std(type_name, **loose)})
        right = _with_element(element_type, {"code": _std(type_name, **strict)})

        tightened, loosened = _run(left, right), _run(right, left)
        assert _entries(tightened) == [TIGHTENED]
        assert _entries(loosened) == [LOOSENED]
        for change in tightened.breaking_changes + loosened.safe_changes:
            assert change.field_name == "code"
            assert f"in {element_type} '{change.element_fqn}'" in change.message

    def test_a_changed_pattern_is_breaking(self):
        report = _run(
            _with_order({"code": _std(pattern="[a-z]+")}),
            _with_order({"code": _std(pattern="[a-z0-9]+")}),
        )
        assert _entries(report) == [TIGHTENED]

    def test_each_changed_option_gives_its_own_entry(self):
        report = _run(
            _with_order({"code": _std(max_length=9, min_value=5)}),
            _with_order({"code": _std(max_length=8, min_value=4)}),
        )
        assert _entries(report) == [TIGHTENED, LOOSENED]

    @pytest.mark.parametrize("flag", ["required", "nullable"])
    def test_required_or_nullable_alone_on_an_int_is_no_check(self, flag):
        plain = _with_order({"qty": _std("Integer")})
        flagged = _with_order({"qty": _std("Integer", **{flag: True})})
        for left, right in ((plain, flagged), (flagged, plain)):
            assert not {TIGHTENED, LOOSENED} & set(_entries(_run(left, right)))

    @pytest.mark.parametrize("option", ["max_length", "min_value"])
    def test_a_type_change_gives_only_the_type_entry(self, option):
        report = _run(
            _with_order({"code": _std("String", **{option: 9})}),
            _with_order({"code": _std("Integer", **{option: 5})}),
        )
        assert _entries(report) == [("breaking", "field_type_changed")]

    def test_a_content_type_change_keeps_the_check_entry(self):
        report = _run(
            _with_order({"tags": _std("List", content_type="String", max_length=5)}),
            _with_order({"tags": _std("List", content_type="Integer", max_length=3)}),
        )
        assert _entries(report) == [("breaking", "field_type_changed"), TIGHTENED]

    def test_a_type_stored_the_same_way_compares_its_options(self):
        old = {"kind": "text", "type": "Text", "max_length": 100, "required": True}
        report = _run(
            _with_order({"note": old}, ir_version="0.4.0"),
            _with_order({"note": _std(max_length=50)}, ir_version="0.5.0"),
        )
        assert _entries(report) == [TIGHTENED]

    @pytest.mark.parametrize("element_type", ["VALUE_OBJECT", "EVENT"])
    @pytest.mark.parametrize(
        ("type_name", "loose", "strict", "parts"),
        [
            ("Integer", {"min_value": 1}, {"min_value": 5}, ("min_value", "1", "5")),
            ("Integer", {"max_value": 9}, {"less_than": 9}, ("max_value", "less_than")),
            ("String", {}, {"min_length": 3}, ("min_length", "3")),
            ("String", {}, {"pattern": "[a-z]+"}, ("pattern", "[a-z]+")),
            ("String", {"choices": ["a", "b"]}, {"choices": ["a"]}, ("choices",)),
            ("String", {}, {"unique": True}, ("unique", "False", "True")),
        ],
    )
    def test_each_option_of_a_value_object_and_an_event(
        self, element_type, type_name, loose, strict, parts
    ):
        left = _with_element(element_type, {"code": _std(type_name, **loose)})
        right = _with_element(element_type, {"code": _std(type_name, **strict)})

        tightened = _run(left, right)
        assert _entries(tightened) == [TIGHTENED]
        assert _entries(_run(right, left)) == [LOOSENED]
        for part in (*parts, "data migration"):
            assert part in tightened.breaking_changes[0].message

    def test_a_value_object_is_covered(self):
        report = _run(
            _with_element("VALUE_OBJECT", {"code": _std(max_length=100)}),
            _with_element("VALUE_OBJECT", {"code": _std(max_length=50)}),
        )
        assert _entries(report) == [TIGHTENED]
        (change,) = report.breaking_changes
        assert change.field_name == "code"
        for part in ("max_length", "100", "50", "data migration"):
            assert part in change.message

    @pytest.mark.parametrize(
        "element_type", ["COMMAND", "PROJECTION", "DATABASE_MODEL"]
    )
    def test_other_elements_get_no_entry(self, element_type):
        validator = {"name": "is_code", "hash": HASH_A}
        report = _run(
            _with_element(
                element_type, {"code": _std(max_length=100)}, ir_version="0.5.0"
            ),
            _with_element(
                element_type,
                {"code": _std(max_length=50, validators=[validator])},
                ir_version="0.5.0",
            ),
        )
        assert _entries(report) == []

    @pytest.mark.parametrize(
        "element_type", ["AGGREGATE", "ENTITY", "VALUE_OBJECT", "EVENT"]
    )
    def test_a_field_renamed_with_an_alias_compares_its_checks(self, element_type):
        report = _run(
            _with_element(element_type, {"name": _std(max_length=100)}),
            _with_element(
                element_type,
                {"full_name": _std(max_length=50, renamed_from=["name"])},
            ),
        )
        assert _entries(report) == [TIGHTENED, ("safe", "field_renamed")]
        (change,) = report.breaking_changes
        assert change.field_name == "full_name"
        assert "Field 'full_name' (renamed from 'name') changes" in change.message

    def test_the_six_change_types_are_neutral_for_avro(self):
        types = [
            "field_check_tightened",
            "field_check_loosened",
            "field_validator_changed",
            "invariant_added",
            "invariant_changed",
            "invariant_removed",
        ]
        report = CompatibilityReport(
            breaking_changes=[
                CompatibilityChange("breaking", "app.Order", change_type, "changed")
                for change_type in types
            ]
        )
        assert report.avro_verdict == "FULL"


def _with_models(fields: dict, stored_names: dict | None = None) -> dict:
    """Return an IR at 0.5.0 whose ``app.Order`` has one database model."""
    model = {"element": "app.Order", "element_type": "DATABASE_MODEL"}
    if stored_names:
        model["stored_names"] = stored_names
    cluster = _make_cluster(
        "Order", fields=fields, database_models={"app.OrderModel": model}
    )
    return _minimal_ir(clusters={"app.Order": cluster}, ir_version="0.5.0")


class TestFieldChecksFollowStoredData:
    """On a saved element, the old check is that of the field whose data is read."""

    def test_a_rename_found_by_its_stored_name(self):
        report = _run(
            _with_models({"name": _std(max_length=100)}),
            _with_models({"full_name": _std(max_length=50)}, {"full_name": "name"}),
        )
        assert [(c.change_type, c.field_name) for c in report.breaking_changes] == [
            ("field_check_tightened", "full_name")
        ]
        assert [c.change_type for c in report.safe_changes] == ["field_renamed"]

    def test_swapped_fields_compare_by_their_data(self):
        """``name`` and ``label`` swap, and only the data of ``name`` gets a stricter check."""
        report = _run(
            _with_models({"name": _std(max_length=100), "label": _std(max_length=20)}),
            _with_models(
                {
                    "label": _std(max_length=90, renamed_from=["name"]),
                    "name": _std(max_length=20, renamed_from=["label"]),
                },
                {"label": "name", "name": "label"},
            ),
        )
        assert [(c.change_type, c.field_name) for c in report.breaking_changes] == [
            ("field_check_tightened", "label")
        ]
        assert "max_length from 100 to 90" in report.breaking_changes[0].message
        assert report.safe_changes == []

    @pytest.mark.parametrize("new_attribute", ["city", "town"])
    def test_an_attribute_of_another_value_object_class(self, new_attribute):
        def build(target: str, attribute: str, **extra: object) -> dict:
            ir = _with_order(
                {"address": {"kind": "value_object", "target": target}},
                ir_version="0.5.0",
            )
            ir["value_objects"] = {
                name: {
                    "element_type": "VALUE_OBJECT",
                    "fqn": name,
                    "fields": {attribute: _std(**extra)},
                }
                for name in ("app.Address", "app.Place")
                if name == target
            }
            return ir

        alias = {} if new_attribute == "city" else {"renamed_from": ["city"]}
        report = _run(
            build("app.Address", "city", max_length=100),
            build("app.Place", new_attribute, max_length=50, **alias),
        )
        tightened = [
            (c.element_fqn, c.field_name)
            for c in report.breaking_changes
            if c.change_type == "field_check_tightened"
        ]
        assert tightened == [("app.Order", f"address__{new_attribute}")]

    @pytest.mark.parametrize(
        "field_name, holder_name, lat_name",
        [
            ("home", "geo", "lat"),
            ("address", "point", "lat"),
            ("home", "point", "latitude"),
        ],
    )
    def test_a_nested_attribute_is_named_by_its_new_path(
        self, field_name, holder_name, lat_name
    ):
        def build(names: tuple[str, str, str], target: str, attributes: dict) -> dict:
            def alias(new: str, old: str) -> dict:
                return {} if new == old else {"renamed_from": [old]}

            name, holder, lat = names
            ir = _with_order(
                {
                    name: {
                        "kind": "value_object",
                        "target": "app.Address",
                        **alias(name, "address"),
                    }
                },
                ir_version="0.5.0",
            )
            nested = {"kind": "value_object", "target": target, **alias(holder, "geo")}
            value_objects = {
                "app.Address": {holder: nested},
                target: {
                    lat: _std(
                        max_length=100 if target == "app.Geo" else 50,
                        **alias(lat, "lat"),
                    ),
                    **attributes,
                },
            }
            ir["value_objects"] = {
                fqn: {"element_type": "VALUE_OBJECT", "fqn": fqn, "fields": fields}
                for fqn, fields in value_objects.items()
            }
            return ir

        report = _run(
            build(("address", "geo", "lat"), "app.Geo", {"gone": _std()}),
            build(
                (field_name, holder_name, lat_name),
                "app.Point",
                {"need": _std(required=True)},
            ),
        )
        found = {
            c.change_type: c
            for c in report.breaking_changes
            if c.element_fqn == "app.Order"
        }
        new_holder = f"{field_name}__{holder_name}"
        tightened = found["field_check_tightened"]
        assert tightened.field_name == f"{new_holder}__{lat_name}"
        assert "(renamed from 'address__geo__lat')" in tightened.message
        assert found["required_field_added"].field_name == f"{new_holder}__need"
        assert found["field_removed"].field_name == "address__geo__gone"


def _with_validators(
    *validators: dict, element_type: str = "AGGREGATE", version: str = "0.5.0"
) -> dict:
    extra = {"validators": list(validators)} if validators else {}
    fields = {"code": _std(nullable=True, **extra)}
    return _with_element(element_type, fields, ir_version=version)


def _regex(pattern: str) -> dict:
    return {"name": "RegexValidator", "hash": HASH_A, "args": {"regex": pattern}}


class TestClassifyFieldValidators:
    CHECK = {"name": "is_code", "hash": HASH_A}

    @pytest.mark.parametrize(
        "element_type", ["AGGREGATE", "ENTITY", "VALUE_OBJECT", "EVENT"]
    )
    def test_an_added_validator_is_breaking_and_a_removed_one_safe(self, element_type):
        without = _with_validators(element_type=element_type)
        having = _with_validators(self.CHECK, element_type=element_type)

        added = _run(without, having)
        assert _entries(added) == [VALIDATOR_CHANGED]
        assert added.breaking_changes[0].field_name == "code"
        assert "adds validator 'is_code'" in added.breaking_changes[0].message
        assert "data migration" in added.breaking_changes[0].message
        assert _entries(_run(having, without)) == [LOOSENED]

    def test_a_different_hash_is_breaking(self):
        report = _run(
            _with_validators(self.CHECK),
            _with_validators({**self.CHECK, "hash": HASH_B}),
        )
        assert _entries(report) == [VALIDATOR_CHANGED]

    def test_different_arguments_are_breaking(self):
        report = _run(_with_validators(_regex("a+")), _with_validators(_regex("b+")))
        assert _entries(report) == [VALIDATOR_CHANGED]
        assert (
            "{'regex': 'a+'} to {'regex': 'b+'}" in report.breaking_changes[0].message
        )

    def test_a_change_of_order_gives_no_entry(self):
        a, b = _regex("a+"), _regex("b+")
        assert _entries(_run(_with_validators(a, b), _with_validators(b, a))) == []

    def test_one_of_two_entries_with_new_arguments_gives_one_entry(self):
        report = _run(
            _with_validators(_regex("a+"), _regex("b+")),
            _with_validators(_regex("b+"), _regex("c+")),
        )
        assert _entries(report) == [VALIDATOR_CHANGED]
        assert "'a+'} to {'regex': 'c+'}" in report.breaking_changes[0].message

    def test_a_validator_with_a_new_name_is_added_and_removed(self):
        report = _run(
            _with_validators(self.CHECK),
            _with_validators({**self.CHECK, "name": "is_sku"}),
        )
        assert _entries(report) == [VALIDATOR_CHANGED, LOOSENED]

    def test_a_missing_hash_counts_as_unchanged(self):
        bare, hashed = (
            _with_validators({"name": "is_code"}),
            _with_validators(self.CHECK),
        )
        assert _entries(_run(bare, hashed)) == []
        assert _entries(_run(hashed, bare)) == []

    def test_an_ir_that_records_no_validators_gives_no_entry(self):
        older, newer = _with_validators(version="0.4.0"), _with_validators(self.CHECK)
        assert _entries(_run(older, newer)) == []
        assert _entries(_run(newer, older)) == []


def _with_invariants(
    element_type: str, version: str = "0.5.0", **by_kind: list
) -> dict:
    ir = _with_element(element_type, {}, ir_version=version)
    cluster = ir["clusters"]["app.Order"]
    if element_type == "AGGREGATE":
        element = cluster["aggregate"]
    else:
        section = "entities" if element_type == "ENTITY" else "value_objects"
        element = cluster[section]["app.Thing"]
    element["invariants"] = {"pre": [], "post": [], **by_kind}
    return ir


class TestClassifyInvariants:
    CHECK = {"name": "check_total", "hash": HASH_A}

    @pytest.mark.parametrize("category", ["pre", "post"])
    @pytest.mark.parametrize("element_type", ["AGGREGATE", "ENTITY", "VALUE_OBJECT"])
    def test_added_changed_and_removed(self, element_type, category):
        without = _with_invariants(element_type)
        having = _with_invariants(element_type, **{category: [self.CHECK]})
        edited = _with_invariants(
            element_type, **{category: [{**self.CHECK, "hash": HASH_B}]}
        )

        cases = [
            (without, having, ("breaking", "invariant_added")),
            (having, edited, ("breaking", "invariant_changed")),
            (having, without, ("safe", "invariant_removed")),
        ]
        for left, right, expected in cases:
            report = _run(left, right)
            assert _entries(report) == [expected]
            (change,) = report.breaking_changes + report.safe_changes
            assert change.field_name is None
            assert "'check_total'" in change.message
            assert f"{element_type} '{change.element_fqn}'" in change.message
            is_breaking = expected[0] == "breaking"
            assert ("data migration" in change.message) == (
                is_breaking and category == "post"
            )
            assert ("next change is refused" in change.message) == (
                is_breaking and category == "pre" and element_type != "VALUE_OBJECT"
            )

    def test_a_name_string_from_an_older_ir_counts_as_unchanged(self):
        report = _run(
            _with_invariants("AGGREGATE", "0.4.0", post=["check_total"]),
            _with_invariants("AGGREGATE", post=[self.CHECK]),
        )
        assert _entries(report) == []


class TestEventFieldChecks:
    @staticmethod
    def _versions(version: int, chain: list[tuple[int, int]]) -> CompatibilityReport:
        """Lower ``max_length`` while the event goes from v1 to *version*."""

        def build(number: int, max_length: int, **ir: object) -> dict:
            validator = {"name": "is_code", "hash": HASH_A if number == 1 else HASH_B}
            fields = {"code": _std(max_length=max_length, validators=[validator])}
            events = {"app.OrderPlaced": _evt("OrderPlaced", number, fields)}
            clusters = {"app.Order": _cluster_with_events(events)}
            return _minimal_ir(clusters=clusters, ir_version="0.5.0", **ir)

        edges = [{"from_version": a, "to_version": b} for a, b in chain]
        return _run(build(1, 100), build(version, 50, upcasters={"OrderPlaced": edges}))

    def test_a_stricter_check_names_an_upcaster(self):
        report = _run(
            _with_event({"code": _std(max_length=100)}),
            _with_event({"code": _std(max_length=50)}),
        )
        assert _entries(report) == [TIGHTENED]
        assert "upcaster to a new `__version__`" in report.breaking_changes[0].message
        assert "data migration" in report.breaking_changes[0].message

    def test_a_stricter_check_of_a_fact_event_names_no_version_bump(self):
        """Protean generates the class at version 1, so no upcaster can cover it."""

        def build(min_length: int) -> dict:
            class Order(Aggregate, fact_events=True):
                note: str = field(min_length=min_length)

            return shared.build_ir(Order)

        (change,) = [
            c
            for c in _run(build(2), build(3)).breaking_changes
            if c.element_fqn.endswith("OrderFactEvent")
        ]
        assert change.change_type == "field_check_tightened"
        assert "min_length from 2 to 3" in change.message
        assert "No upcaster can correct stored fact events" in change.message
        assert "Keep the old rule" in change.message
        assert "data migration" not in change.message

    def test_a_looser_check_is_safe_without_an_upcaster(self):
        report = _run(
            _with_event({"code": _std(max_length=100)}),
            _with_event({"code": _std(max_length=200)}),
        )
        assert _entries(report) == [LOOSENED]

    @pytest.mark.parametrize(
        ("version", "chain"), [(2, [(1, 2)]), (3, [(1, 2), (2, 3)])]
    )
    def test_a_full_upcaster_chain_makes_the_changes_safe(self, version, chain):
        report = self._versions(version, chain)
        assert report.breaking_changes == []
        assert {
            c.change_type: c.mitigated_by for c in report.safe_changes
        } == dict.fromkeys(
            ["field_check_tightened", "field_validator_changed", "type_string_changed"],
            f"upcaster OrderPlaced v1->v{version}",
        )

    def test_a_chain_with_a_gap_leaves_them_breaking(self):
        report = self._versions(3, [(2, 3)])
        assert {TIGHTENED, VALIDATOR_CHANGED} < set(_entries(report))
        assert report.safe_changes == []


def _shared_ir(shared_types: dict[str, dict], **fields: str | dict) -> dict:
    """Return an IR in which a field given as a string uses that shared type."""
    ir = _with_order(
        {
            name: {"kind": "standard", "shared_type": f} if isinstance(f, str) else f
            for name, f in fields.items()
        },
        ir_version="0.5.0",
    )
    ir["shared_types"] = {
        name: {
            "name": name.rpartition(".")[2],
            "targets": [],
            "type": "String",
            **options,
        }
        for name, options in shared_types.items()
    }
    return ir


class TestSharedTypeChecks:
    def test_a_stricter_shared_type_gives_one_entry_for_each_user(self):
        def build(max_length: int) -> dict:
            ir = _shared_ir(
                {"app.Code": {"max_length": max_length}},
                first="app.Code",
                second="app.Code",
                plain=_std(max_length=100),
            )
            line = {"code": {"kind": "standard", "shared_type": "app.Code"}}
            ir["clusters"]["app.Order"]["entities"] = {
                "app.Line": _make_entity("Line", "app.Line", line)
            }
            return ir

        report = _run(build(100), build(50))
        assert _entries(report) == [TIGHTENED] * 3
        assert [(c.element_fqn, c.field_name) for c in report.breaking_changes] == [
            ("app.Order", "first"),
            ("app.Order", "second"),
            ("app.Line", "code"),
        ]
        assert all(
            "shared type 'app.Code'" in c.message for c in report.breaking_changes
        )

    @pytest.mark.parametrize("element_type", ["VALUE_OBJECT", "EVENT"])
    def test_a_value_object_and_an_event_name_the_shared_type(self, element_type):
        def build(max_length: int) -> dict:
            ir = _shared_ir({"app.Code": {"max_length": max_length}})
            code = {"code": {"kind": "standard", "shared_type": "app.Code"}}
            ir["clusters"] = _with_element(element_type, code)["clusters"]
            return ir

        report = _run(build(100), build(50))
        assert _entries(report) == [TIGHTENED]
        assert "(shared type 'app.Code')" in report.breaking_changes[0].message

    def test_a_move_between_shared_types_names_both(self):
        types = {"app.Long": {"max_length": 100}, "app.Short": {"max_length": 50}}
        report = _run(
            _shared_ir(types, code="app.Long"), _shared_ir(types, code="app.Short")
        )
        assert _entries(report) == [TIGHTENED]
        assert (
            "(shared type changed from 'app.Long' to 'app.Short')"
            in report.breaking_changes[0].message
        )

    def test_a_field_that_gains_or_drops_a_shared_type_names_it(self):
        types = {"app.Short": {"max_length": 50}}
        shared_ir = _shared_ir(types, code="app.Short")
        plain = _shared_ir(types, code=_std(max_length=100))

        gained, dropped = _run(plain, shared_ir), _run(shared_ir, plain)
        assert _entries(gained) == [TIGHTENED]
        assert "now uses shared type 'app.Short'" in gained.breaking_changes[0].message
        assert _entries(dropped) == [LOOSENED]
        assert (
            "no longer uses shared type 'app.Short'" in dropped.safe_changes[0].message
        )

    def test_a_field_with_its_own_option_on_top_ignores_the_shared_value(self):
        def build(max_length: int) -> dict:
            own = {"kind": "standard", "shared_type": "app.Code", "max_length": 20}
            return _shared_ir({"app.Code": {"max_length": max_length}}, code=own)

        assert _entries(_run(build(100), build(50))) == []

    def test_built_irs_of_two_shared_types(self):
        """``CustomerId`` allows 36 characters and ``OrderId`` 8."""
        report = _run(
            shared.order_ir(shared.CustomerId), shared.order_ir(shared.OrderId)
        )
        assert _entries(report) == [TIGHTENED]
        assert "max_length from 36 to 8" in report.breaking_changes[0].message


def _built_order(annotations: dict, *checks: str, **declared: object) -> dict:
    """Return the built IR of an ``Order`` with the invariants named in *checks*."""

    def check(self) -> None:
        """Accept every order."""

    invariants = {name: invariant.post(check) for name in checks}
    order = type(
        "Order",
        (Aggregate,),
        {
            "__module__": "shop",
            "__annotations__": annotations,
            **declared,
            **invariants,
        },
    )
    return shared.build_ir(order)


class TestChecksOfBuiltDomains:
    def test_a_field_that_becomes_the_identifier_gains_uniqueness(self):
        def build(identifier: str) -> dict:
            return _built_order(
                {"ref": str, "code": str},
                **{
                    name: field(max_length=9, identifier=name == identifier)
                    for name in ("ref", "code")
                },
            )

        report = _run(build("ref"), build("code"))
        assert [(c.change_type, c.field_name) for c in report.breaking_changes] == [
            ("field_check_tightened", "code")
        ]
        assert [(c.change_type, c.field_name) for c in report.safe_changes] == [
            ("field_check_loosened", "ref")
        ]

    def test_an_optional_string_that_becomes_required_gains_a_min_length(self):
        report = _run(
            _built_order({"note": str | None}, note=None), _built_order({"note": str})
        )
        (change,) = [
            c
            for c in report.breaking_changes
            if c.change_type == "field_check_tightened"
        ]
        assert "adds min_length 1" in change.message

    def test_an_enum_that_loses_a_member_is_breaking(self):
        full = Enum("Status", {"OPEN": "open", "CLOSED": "closed"})
        fewer = Enum("Status", {"OPEN": "open"})
        report = _run(_built_order({"status": full}), _built_order({"status": fewer}))
        assert _entries(report) == [TIGHTENED]
        assert "choices from ['closed', 'open'] to ['open']" in (
            report.breaking_changes[0].message
        )

    def test_a_validator_and_an_invariant_that_are_added(self):
        plain = _built_order({"email": str}, email=field())
        checked = _built_order(
            {"email": str},
            "check_total",
            email=field(validators=[shared.is_company_domain]),
        )
        assert _entries(_run(plain, checked)) == [
            VALIDATOR_CHANGED,
            ("breaking", "invariant_added"),
        ]


TAGS = {
    "kind": "standard",
    "type": "List",
    "content_type": "String",
    "default": "<callable>",
}
LINES = {"kind": "has_many", "target": "app.Line"}
KEPT = {"a": _fld(required=True)}


@pytest.mark.no_test_domain
class TestAvroSafetyOfAFieldThatIsNotRequired:
    """Data can lack a field only when the reader's Avro schema has a default for it."""

    UNREADABLE = pytest.mark.parametrize(
        "spec",
        [TAGS, LINES, _fld(default="<callable>"), _fld()],
        ids=["default-factory", "has-many", "callable-default", "no-default"],
    )
    READABLE = pytest.mark.parametrize(
        "spec",
        [
            {**TAGS, "nullable": True},
            _fld(nullable=True),
            _fld(default="x"),
            _fld("Integer", default=0),
            {"kind": "reference", "target": "app.Customer"},
        ],
        ids=["nullable-list", "nullable", "static-default", "zero", "reference"],
    )

    @staticmethod
    def _added(spec: dict, version: str = "0.5.0") -> CompatibilityChange:
        report = _run(
            _with_event(KEPT, ir_version="0.5.0"),
            _with_event({**KEPT, "f": spec}, ir_version=version),
        )
        assert report.breaking_changes == []
        (change,) = report.safe_changes
        assert change.change_type == "optional_field_added"
        return change

    @staticmethod
    def _removed(spec: dict, version: str = "0.5.0") -> CompatibilityChange:
        report = _run(
            _with_event({**KEPT, "f": spec}, ir_version=version),
            _with_event(KEPT, ir_version="0.5.0"),
        )
        (change,) = report.breaking_changes
        assert change.change_type == "field_removed"
        return change

    @UNREADABLE
    def test_a_field_with_no_avro_default(self, spec):
        assert self._added(spec).backward_safe is False
        assert self._removed(spec).forward_safe is False

    @READABLE
    def test_a_field_with_an_avro_default(self, spec):
        assert self._added(spec).backward_safe is True
        assert self._removed(spec).forward_safe is True

    @pytest.mark.parametrize(
        ("spec", "backward_safe"), [(_fld(), True), (TAGS, True), (LINES, False)]
    )
    def test_a_field_added_in_an_older_right_ir(self, spec, backward_safe):
        """The generator reads an optional field of an older IR as one that accepts ``None``."""
        assert self._added(spec, "0.4.0").backward_safe is backward_safe

    @pytest.mark.parametrize("spec", [_fld(), TAGS, LINES])
    def test_a_field_removed_from_an_older_left_ir(self, spec):
        """The schema that 0.18 wrote gives every optional field the default ``null``."""
        assert self._removed(spec, "0.4.0").forward_safe is True

    @pytest.mark.parametrize(
        ("spec", "verdict"), [(TAGS, "BACKWARD"), (_fld(default="x"), "FULL")]
    )
    def test_an_expected_removal(self, spec, verdict):
        deprecated = {**spec, "deprecated": {"since": "0.1", "removal": "0.2"}}
        report = _run(
            _with_event({**KEPT, "f": deprecated}, ir_version="0.5.0"),
            _with_event(KEPT, ir_version="0.5.0"),
            current_version="0.3",
        )
        (change,) = report.safe_changes
        assert change.change_type == "field_removed"
        assert report.avro_verdict == verdict

    @pytest.mark.parametrize(("amount", "readable"), [("1.50", True), ("1.505", False)])
    def test_a_value_object_default(self, amount, readable):
        """The default counts only when the value object's own Avro types can hold it."""
        money = {
            "element_type": "VALUE_OBJECT",
            "name": "Money",
            "fqn": "app.Money",
            "fields": {"amount": _fld("Decimal", precision=10, scale=2)},
        }
        fee = {"kind": "value_object", "target": "app.Money"}
        fields = {**KEPT, "fee": {**fee, "default": {"amount": amount}}}
        value_objects = {"app.Money": money}
        old = _with_event(KEPT, ir_version="0.5.0", value_objects=value_objects)
        new = _with_event(fields, ir_version="0.5.0", value_objects=value_objects)

        assert _run(old, new).avro_verdict == ("FULL" if readable else "FORWARD")
        assert _run(new, old).avro_verdict == ("FULL" if readable else "BACKWARD")

    @pytest.mark.parametrize(
        ("spec", "verdict", "types"),
        [
            (
                _fld("Integer", default=0),
                "BACKWARD",
                """from 'long' to '["null", "long"]'""",
            ),
            (
                _fld(required=True, nullable=True),
                "FORWARD",
                """from '["null", "string"]' to 'string'""",
            ),
        ],
    )
    def test_an_unchanged_field_against_an_older_right_ir(self, spec, verdict, types):
        older = {key: value for key, value in spec.items() if key != "nullable"}
        report = _run(
            _with_event({**KEPT, "f": spec}, ir_version="0.5.0"),
            _with_event({**KEPT, "f": older}, ir_version="0.4.0"),
        )
        assert (report.breaking_changes, report.safe_changes) == ([], [])
        (change,) = report.avro_type_changes
        assert types in change.message
        assert report.avro_verdict == verdict

    def test_a_declared_rename_in_an_older_right_ir(self):
        report = _run(
            _with_event({"f": _fld("Integer", default=0)}, ir_version="0.5.0"),
            _with_event(
                {"g": _fld("Integer", default=0, renamed_from=["f"])},
                ir_version="0.4.0",
            ),
        )
        assert report.breaking_changes == []
        (change,) = report.avro_type_changes
        assert change.field_name == "g"
        # An old reader fills ``f`` from its default ``0``.
        assert report.avro_verdict == "FULL"

    def test_two_older_irs(self):
        old = _with_event(KEPT, ir_version="0.4.0")
        new = _with_event({**KEPT, "f": _fld()}, ir_version="0.4.0")

        assert _run(old, new).avro_verdict == "FULL"
        assert _run(new, old).avro_verdict == "FULL"

    @pytest.mark.parametrize(
        ("version", "verdict"), [("0.5.0", "BACKWARD"), ("0.4.0", "FULL")]
    )
    def test_a_declared_rename(self, version, verdict):
        report = _run(
            _with_event({"f": TAGS}, ir_version=version),
            _with_event({"g": {**TAGS, "renamed_from": ["f"]}}, ir_version="0.5.0"),
        )
        (change,) = report.safe_changes
        assert change.change_type == "field_renamed"
        # An unchanged null branch is no part of this test, so read the entry alone.
        entry = CompatibilityReport(safe_changes=[change])
        assert entry.avro_verdict == verdict

    @pytest.mark.parametrize(
        ("spec", "value", "readable"),
        [
            (TAGS, ["a"], False),
            ({**TAGS, "nullable": True}, None, True),
            (_fld(default="x"), "a", True),
        ],
    )
    def test_the_safety_matches_fastavro(self, spec, value, readable):
        resolves = TestVerdictMatchesFastavro()._resolves
        fields = {**KEPT, "f": spec}

        assert self._added(spec).backward_safe is readable
        assert resolves(KEPT, fields, {"a": "k"}) is readable
        assert self._removed(spec).forward_safe is readable
        assert resolves(fields, KEPT, {"a": "k", "f": value}) is True

    def test_an_unchanged_defaulted_field_against_an_older_ir(self):
        """0.18 gave the field a ``null`` branch, and the newer schema gives it none."""
        spec = _fld("Integer", default=0)
        report = _run(
            _with_event({"f": spec}, ir_version="0.4.0"),
            _with_event({"f": spec}, ir_version="0.5.0"),
        )
        assert (report.breaking_changes, report.safe_changes) == ([], [])
        (change,) = report.avro_type_changes
        assert """from '["null", "long"]' to 'long'""" in change.message
        assert report.avro_verdict == "FORWARD"


@pytest.mark.no_test_domain
class TestAvroNullBranchOfAnItemAgainstAnOlderIR:
    """An IR older than v0.5.0 gives a bare item type, and the newer schema adds its ``null`` branch."""

    @staticmethod
    def _tags(content_type: str = "String", **extra: object) -> dict:
        return _std("List", content_type=content_type, required=True, **extra)

    @pytest.mark.parametrize(
        ("content_type", "old_items", "new_items"),
        [
            ("String", "string", '["null", "string"]'),
            ("Date", "int", '["null", "int"]'),
        ],
    )
    def test_an_unchanged_field_is_backward(self, content_type, old_items, new_items):
        report = _run(
            _with_event({"f": self._tags(content_type)}, ir_version="0.4.0"),
            _with_event(
                {"f": self._tags(content_type, content_nullable=True)},
                ir_version="0.5.0",
            ),
        )
        assert (report.breaking_changes, report.safe_changes) == ([], [])
        (change,) = report.avro_type_changes
        assert f'"items": "{old_items}"' in change.message
        assert f'"items": {new_items}' in change.message
        assert report.avro_verdict == "BACKWARD"

    @pytest.mark.parametrize("recorded", ["Union", "Optional"])
    @pytest.mark.parametrize(
        ("content_type", "verdict"), [("String", "BACKWARD"), ("Date", "NONE")]
    )
    def test_the_item_type_that_0_18_recorded_is_breaking(
        self, recorded, content_type, verdict
    ):
        report = _run(
            _with_event({"f": self._tags(recorded)}, ir_version="0.3.0"),
            _with_event(
                {"f": self._tags(content_type, content_nullable=True)},
                ir_version="0.5.0",
            ),
        )
        (change,) = report.breaking_changes
        assert change.change_type == "field_type_changed"
        assert f"from '{recorded}' to '{content_type}'" in change.message
        assert report.avro_verdict == verdict

    @pytest.mark.parametrize("kind", ["value_object_list", "value_object_dict"])
    def test_an_unchanged_value_object_collection_is_backward(self, kind):
        gems = {"kind": kind, "target": "app.Gem", "required": True}
        report = _run(
            _with_event({"f": gems}, ir_version="0.4.0"),
            _with_event({"f": {**gems, "content_nullable": True}}, ir_version="0.5.0"),
        )
        assert len(report.avro_type_changes) == 1
        assert report.avro_verdict == "BACKWARD"

    def test_a_changed_item_type_is_unsafe_both_ways(self):
        report = _run(
            _with_event({"f": self._tags()}, ir_version="0.4.0"),
            _with_event(
                {"f": self._tags("Integer", content_nullable=True)}, ir_version="0.5.0"
            ),
        )
        (change,) = report.breaking_changes
        assert change.change_type == "field_type_changed"
        assert report.avro_verdict == "NONE"

    def test_a_field_that_loses_its_own_null_branch_is_unsafe_both_ways(self):
        """The field's branch goes and the item's branch comes, so each schema fails on a ``None`` that the other writes."""
        tags = _std("List", content_type="String", default="<callable>")
        report = _run(
            _with_event({"f": tags}, ir_version="0.4.0"),
            _with_event({"f": {**tags, "content_nullable": True}}, ir_version="0.5.0"),
        )
        assert len(report.avro_type_changes) == 1
        assert report.avro_verdict == "NONE"

    def test_an_older_right_ir_is_forward(self):
        report = _run(
            _with_event({"f": self._tags(content_nullable=True)}, ir_version="0.5.0"),
            _with_event({"f": self._tags()}, ir_version="0.4.0"),
        )
        assert (report.breaking_changes, report.safe_changes) == ([], [])
        (change,) = report.avro_type_changes
        assert """"items": ["null", "string"]}' to '{""" in change.message
        assert report.avro_verdict == "FORWARD"

    def test_an_optional_field_against_an_older_right_ir_is_forward(self):
        """The field has its own ``null`` branch on both sides."""
        tags = _std("List", content_type="String")
        newer = {**tags, "nullable": True, "content_nullable": True}
        report = _run(
            _with_event({"f": newer}, ir_version="0.5.0"),
            _with_event({"f": tags}, ir_version="0.4.0"),
        )
        assert (report.breaking_changes, report.safe_changes) == ([], [])
        assert len(report.avro_type_changes) == 1
        assert report.avro_verdict == "FORWARD"

    def test_a_renamed_required_field_in_an_older_right_ir(self):
        report = _run(
            _with_event({"f": self._tags(content_nullable=True)}, ir_version="0.5.0"),
            _with_event({"g": self._tags(renamed_from=["f"])}, ir_version="0.4.0"),
        )
        (change,) = report.avro_type_changes
        assert change.field_name == "g"
        # ``f`` has no default, so an old reader cannot fill it.
        assert (change.backward_safe, change.forward_safe) == (False, False)

    @pytest.mark.parametrize("versions", [("0.4.0", "0.5.0"), ("0.5.0", "0.4.0")])
    def test_a_collection_that_refuses_none_adds_no_entry(self, versions):
        left, right = (_with_event({"f": self._tags()}, ir_version=v) for v in versions)
        report = _run(left, right)
        assert report.avro_type_changes == []
        assert report.avro_verdict == "FULL"

    def test_the_verdict_matches_fastavro(self):
        resolves = TestVerdictMatchesFastavro()._resolves
        old, new = {"f": self._tags()}, {"f": self._tags(content_nullable=True)}
        report = _run(
            _with_event(old, ir_version="0.4.0"), _with_event(new, ir_version="0.5.0")
        )

        assert report.avro_verdict == "BACKWARD"
        assert resolves(old, new, {"f": ["x"]}) is True
        assert resolves(new, old, {"f": ["x", None]}) is False
