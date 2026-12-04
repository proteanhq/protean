"""Tests that validate generated IR output against the JSON Schema."""

import json
from datetime import date, datetime
from decimal import Decimal as PyDecimal
from enum import Enum
from pathlib import Path

import pytest
from jsonschema import ValidationError, validate

from protean import Domain
from protean.fields.simple import (
    Boolean,
    Date,
    DateTime,
    Decimal,
    Float,
    Integer,
)
from protean.ir import EXAMPLES_DIR, load_schema
from protean.ir.builder import IRBuilder

from .elements import (
    build_cluster_test_domain,
    build_command_event_test_domain,
    build_database_model_domain,
    build_domain_service_domain,
    build_es_aggregate_domain,
    build_extended_field_test_domain,
    build_field_test_domain,
    build_handler_test_domain,
    build_integration_domain,
    build_process_manager_domain,
    build_resilient_handler_test_domain,
    build_status_field_domain,
    build_via_and_min_length_domain,
)


@pytest.fixture(scope="module")
def schema():
    """Load the IR JSON Schema once per module."""
    return load_schema()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_DOMAIN_BUILDERS = [
    pytest.param(build_field_test_domain, id="field_test"),
    pytest.param(build_extended_field_test_domain, id="extended_field_test"),
    pytest.param(build_via_and_min_length_domain, id="via_and_min_length"),
    pytest.param(build_cluster_test_domain, id="cluster_test"),
    pytest.param(build_command_event_test_domain, id="command_event_test"),
    pytest.param(build_handler_test_domain, id="handler_test"),
    pytest.param(build_resilient_handler_test_domain, id="resilient_handler_test"),
    pytest.param(build_es_aggregate_domain, id="es_aggregate"),
    pytest.param(build_domain_service_domain, id="domain_service"),
    pytest.param(build_process_manager_domain, id="process_manager"),
    pytest.param(build_status_field_domain, id="status_field"),
    pytest.param(build_database_model_domain, id="database_model"),
    pytest.param(build_integration_domain, id="integration"),
]


def _example_files():
    """Yield parametrized paths for each example JSON file."""
    for path in sorted(EXAMPLES_DIR.glob("*.json")):
        yield pytest.param(path, id=path.stem)


# ---------------------------------------------------------------------------
# Test domain IR validates against schema
# ---------------------------------------------------------------------------


@pytest.mark.no_test_domain
class TestGeneratedIRValidation:
    """Validate IR generated from each test domain against the JSON Schema."""

    @pytest.mark.parametrize("builder", _DOMAIN_BUILDERS)
    def test_generated_ir_validates(self, schema, builder):
        domain = builder()
        ir_builder = IRBuilder(domain)
        ir = ir_builder.build()
        try:
            validate(instance=ir, schema=schema)
        except ValidationError as exc:
            pytest.fail(
                f"IR from {builder.__name__} failed schema validation:\n"
                f"  Path: {'.'.join(str(p) for p in exc.absolute_path)}\n"
                f"  Message: {exc.message}"
            )


# ---------------------------------------------------------------------------
# Example file IR validates against schema
# ---------------------------------------------------------------------------


@pytest.mark.no_test_domain
class TestExampleFileValidation:
    """Validate shipped example IR files against the JSON Schema."""

    @pytest.mark.parametrize("example_path", list(_example_files()))
    def test_example_validates_against_schema(self, schema, example_path: Path):
        data = json.loads(example_path.read_text(encoding="utf-8"))
        try:
            validate(instance=data, schema=schema)
        except ValidationError as exc:
            pytest.fail(
                f"{example_path.name} failed schema validation:\n"
                f"  Path: {'.'.join(str(p) for p in exc.absolute_path)}\n"
                f"  Message: {exc.message}"
            )


class _Level(Enum):
    LOW = 1
    HIGH = 3


@pytest.mark.no_test_domain
class TestNumericChoicesValidation:
    """Validate IR whose fields carry numeric choices against the JSON Schema."""

    def test_numeric_choices_validate(self, schema):
        domain = Domain(name="NumericChoices", root_path=".")

        @domain.aggregate
        class Gauge:
            size = Integer(choices=[2, 4, 10])
            level = Integer(choices=_Level)
            ratio = Float(choices=[0.5, 1.5])

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()
        cluster = next(iter(ir["clusters"].values()))
        assert cluster["aggregate"]["fields"]["level"]["choices"] == [1, 3]
        validate(instance=ir, schema=schema)

    def test_choices_of_every_scalar_field_validate(self, schema):
        domain = Domain(name="ScalarChoices", root_path=".")

        @domain.aggregate
        class Gauge:
            flag = Boolean(choices=[True, False])
            price = Decimal(choices=[PyDecimal("2.5"), PyDecimal("10.50")])
            day = Date(choices=[date(2020, 1, 1)])
            at = DateTime(choices=[datetime(2020, 1, 1, 9, 30)])

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()
        fields = next(iter(ir["clusters"].values()))["aggregate"]["fields"]
        assert fields["flag"]["choices"] == [False, True]
        validate(instance=ir, schema=schema)

    def test_object_choice_fails_validation(self, schema):
        domain = Domain(name="ObjectChoice", root_path=".")

        @domain.aggregate
        class Gauge:
            size = Integer(choices=[2, 4])

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()
        cluster = next(iter(ir["clusters"].values()))
        cluster["aggregate"]["fields"]["size"]["choices"] = [{"value": 2}]
        with pytest.raises(ValidationError):
            validate(instance=ir, schema=schema)
