import json
from decimal import Decimal

import pytest
from jsonschema import ValidationError, validate

from protean.fields import auto, field
from protean.ir import SCHEMA_PATH, load_schema
from tests.ir.support import shared_types as shared


@pytest.mark.no_test_domain
class TestSchemaFile:
    def test_schema_file_loads_as_a_json_schema_object(self):
        assert SCHEMA_PATH.exists(), f"Schema file missing at {SCHEMA_PATH}"
        data = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        assert isinstance(data, dict)

        schema = load_schema()
        assert isinstance(schema, dict)
        assert "properties" in schema
        assert "required" in schema

    def test_schema_meta_keys(self):
        schema = load_schema()
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert (
            schema["$id"] == "https://docs.proteanhq.com/assets/ir/v0.5.0/schema.json"
        )
        assert schema["title"] == "Protean IR v0.5.0"
        assert "$defs" in schema


@pytest.mark.no_test_domain
class TestSchemaCompleteness:
    def test_all_element_definitions_present(self):
        defs = load_schema()["$defs"]
        expected = [
            "aggregate",
            "application_service",
            "command",
            "command_handler",
            "database_model",
            "domain_service",
            "entity",
            "event",
            "event_handler",
            "process_manager",
            "projection",
            "projector",
            "query",
            "query_handler",
            "repository",
            "subscriber",
            "value_object",
        ]
        for defn in expected:
            assert defn in defs, f"Missing $defs/{defn}"

    def test_field_kind_definitions_present(self):
        defs = load_schema()["$defs"]
        field_kinds = [
            "field_auto",
            "field_has_many",
            "field_has_one",
            "field_reference",
            "field_standard",
            "field_value_object",
            "field_value_object_dict",
            "field_value_object_list",
            "field_value_object_set",
        ]
        for kind in field_kinds:
            assert kind in defs, f"Missing $defs/{kind}"

    def test_elements_index_requires_all_types(self):
        elements_index = load_schema()["$defs"]["elements_index"]
        required = elements_index["required"]
        expected_types = [
            "AGGREGATE",
            "APPLICATION_SERVICE",
            "COMMAND",
            "COMMAND_HANDLER",
            "DATABASE_MODEL",
            "DOMAIN_SERVICE",
            "ENTITY",
            "EVENT",
            "EVENT_HANDLER",
            "PROCESS_MANAGER",
            "PROJECTION",
            "PROJECTOR",
            "QUERY",
            "QUERY_HANDLER",
            "REPOSITORY",
            "SUBSCRIBER",
            "VALUE_OBJECT",
        ]
        for etype in expected_types:
            assert etype in required, f"Missing element type {etype} in elements_index"

    def test_top_level_required_properties(self):
        schema = load_schema()
        required = schema["required"]
        expected = [
            "$schema",
            "ir_version",
            "checksum",
            "domain",
            "clusters",
            "projections",
            "flows",
            "elements",
            "diagnostics",
        ]
        for prop in expected:
            assert prop in required, f"Missing required property: {prop}"

    def test_generated_at_is_optional(self):
        """``generated_at`` is a documented property that ``required`` leaves out.

        ``protean ir show --canonical`` writes baselines without it. Because
        ``required`` leaves it out, those baselines pass schema validation and
        still carry a ``$schema`` pointer.
        """
        schema = load_schema()
        assert "generated_at" in schema["properties"]
        assert "generated_at" not in schema["required"]


@pytest.mark.no_test_domain
class TestSharedTypeEntries:
    @pytest.mark.parametrize(
        "annotation, declare",
        [
            (shared.OrderId, None),
            (shared.OrderId | None, lambda: None),
            (shared.WorkEmail, None),
            (shared.BareId, lambda: auto(identifier=True)),
            (list[shared.CustomerId], None),
            (shared.Emails, None),
            (shared.Status, None),
            (shared.ShipTo, None),
            (shared.Stops, None),
            (shared.ShortStops, None),
            (shared.Amount, lambda: field(min_value=Decimal("0.01"))),
            (shared.Price, None),
        ],
    )
    def test_the_built_ir_passes(self, annotation, declare):
        ir = shared.order_ir(annotation, declare)
        assert ir["shared_types"]
        validate(instance=ir, schema=load_schema())

    @pytest.mark.parametrize(
        "annotation, kind",
        [
            (shared.OrderId, "standard"),
            (shared.ShipTo, "value_object"),
            (shared.Stops, "value_object_list"),
            (shared.AddressSet, "value_object_set"),
            (shared.AddressMap, "value_object_dict"),
        ],
    )
    def test_a_field_with_no_type_key_and_no_shared_type_fails(self, annotation, kind):
        ir = shared.order_ir(annotation)
        entry = shared.value_field(ir)
        assert entry["kind"] == kind
        del entry["shared_type"]
        with pytest.raises(ValidationError):
            validate(instance=ir, schema=load_schema())

    def test_an_auto_field_with_no_type_and_no_shared_type_fails(self):
        ir = shared.order_ir(shared.BareId, lambda: auto(identifier=True))
        entry = shared.value_field(ir)
        assert entry["kind"] == "auto"
        assert "type" not in entry
        validate(instance=ir, schema=load_schema())
        del entry["shared_type"]
        with pytest.raises(ValidationError):
            validate(instance=ir, schema=load_schema())

    def test_only_a_decimal_entry_holds_a_bound_as_text(self):
        ir = shared.order_ir(shared.Price)
        entry = ir["shared_types"][shared.fqn(shared.Price)]
        assert entry["min_value"] == "0.01"
        validate(instance=ir, schema=load_schema())
        entry["type"] = "Float"
        with pytest.raises(ValidationError):
            validate(instance=ir, schema=load_schema())

    @pytest.mark.parametrize("missing", ["type", "name", "targets"])
    def test_an_entry_that_lacks_a_required_key_fails(self, missing):
        ir = shared.order_ir(shared.OrderId)
        del ir["shared_types"][shared.fqn(shared.OrderId)][missing]
        with pytest.raises(ValidationError):
            validate(instance=ir, schema=load_schema())
