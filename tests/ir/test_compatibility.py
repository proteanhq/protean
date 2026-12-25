from __future__ import annotations

import copy

import pytest

from protean.fields import auto, field
from protean.ir.diff import (
    CompatibilityChange,
    CompatibilityReport,
    classify_changes,
    diff_ir,
)
from protean.utils.upcasting import missing_upcaster_source_versions
from tests.ir.support import shared_types as shared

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


def _run(left: dict, right: dict) -> CompatibilityReport:
    diff = diff_ir(left, right)
    return classify_changes(diff, left, right)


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

    def test_non_type_field_attribute_change_produces_no_entry(self):
        left = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    fields={
                        "name": {
                            "kind": "standard",
                            "type": "String",
                            "max_length": 100,
                        }
                    },
                )
            }
        )
        right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    fields={
                        "name": {
                            "kind": "standard",
                            "type": "String",
                            "max_length": 200,
                        }
                    },
                )
            }
        )
        report = _run(left, right)
        assert report.breaking_changes == []
        assert report.safe_changes == []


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
        new = {"a": _fld("String", required=True), "note": _fld("String")}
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
