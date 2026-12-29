import io
import json
from datetime import date, datetime
from decimal import Decimal as PyDecimal
from enum import Enum
from pathlib import Path

import pytest
from jsonschema import ValidationError, validate

from protean import Aggregate, Domain, Event
from protean.fields import field
from protean.ir import EXAMPLES_DIR, load_schema
from protean.ir.builder import IRBuilder
from protean.ir.generators.avro import generate_avro_schemas
from protean.ir.generators.schema import generate_schemas
from protean.utils import fqn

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
    return load_schema()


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
    for path in sorted(EXAMPLES_DIR.glob("*.json")):
        yield pytest.param(path, id=path.stem)


@pytest.mark.no_test_domain
class TestGeneratedIRValidation:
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


@pytest.mark.no_test_domain
class TestExampleFileValidation:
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


class Gauge(Aggregate):
    size: int | None = field(choices=[2, 4, 10], default=None)
    level: _Level | None = None
    ratio: float | None = field(choices=[0.5, 1.5], default=None)


class GaugeWithFlag(Aggregate):
    flag: bool | None = field(choices=[True, False], default=None)
    price: PyDecimal | None = field(
        choices=[PyDecimal("2.5"), PyDecimal("10.50")], default=None
    )
    day: date | None = field(choices=[date(2020, 1, 1)], default=None)
    at: datetime | None = field(choices=[datetime(2020, 1, 1, 9, 30)], default=None)


class GaugeWithoutLevel(Aggregate):
    size: int | None = field(choices=[2, 4], default=None)


@pytest.mark.no_test_domain
class TestNumericChoicesValidation:
    def test_numeric_choices_validate(self, schema):
        domain = Domain(name="NumericChoices", root_path=".")
        try:
            domain.register(Gauge)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()
            cluster = next(iter(ir["clusters"].values()))
            assert cluster["aggregate"]["fields"]["level"]["choices"] == [1, 3]
            validate(instance=ir, schema=schema)
        finally:
            domain.close()

    def test_choices_of_every_scalar_field_validate(self, schema):
        domain = Domain(name="ScalarChoices", root_path=".")
        try:
            domain.register(GaugeWithFlag)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()
            fields = next(iter(ir["clusters"].values()))["aggregate"]["fields"]
            assert fields["flag"]["choices"] == [False, True]
            validate(instance=ir, schema=schema)
        finally:
            domain.close()

    def test_object_choice_fails_validation(self, schema):
        domain = Domain(name="ObjectChoice", root_path=".")
        try:
            domain.register(GaugeWithoutLevel)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()
            cluster = next(iter(ir["clusters"].values()))
            cluster["aggregate"]["fields"]["size"]["choices"] = [{"value": 2}]
            with pytest.raises(ValidationError):
                validate(instance=ir, schema=schema)
        finally:
            domain.close()


class Counter(Aggregate):
    count: int = 0


class Counted(Event, part_of=Counter):
    count: int = 0
    named: str = "x"
    odd: str | None = "a"


class TestPayloadOfDefaultedFields:
    @pytest.fixture
    def ir(self, test_domain):
        test_domain.register(Counter)
        test_domain.register(Counted)
        test_domain.init(traverse=False)
        return test_domain.to_ir()

    @staticmethod
    def _payload() -> dict:
        payload = Counted(count=1, named="y", odd=None).to_dict()
        payload.pop("_metadata")
        return payload

    def test_the_json_schema_accepts_what_the_domain_writes(self, ir):
        validate(instance=self._payload(), schema=generate_schemas(ir)[fqn(Counted)])

    @pytest.mark.parametrize("name", ["count", "named"])
    def test_the_json_schema_refuses_none_as_the_domain_does(self, ir, name):
        payload = {**self._payload(), name: None}

        with pytest.raises(ValidationError, match="None is not of type"):
            validate(instance=payload, schema=generate_schemas(ir)[fqn(Counted)])

    def test_the_payload_round_trips_through_avro(self, ir):
        fastavro = pytest.importorskip("fastavro")
        schema = fastavro.parse_schema(generate_avro_schemas(ir)[fqn(Counted)])
        buffer = io.BytesIO()
        fastavro.schemaless_writer(buffer, schema, self._payload())
        buffer.seek(0)

        assert fastavro.schemaless_reader(buffer, schema) == {
            "count": 1,
            "named": "y",
            "odd": None,
        }
