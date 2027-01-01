import copy
import datetime
import json

import jsonschema
import pytest
from typer.testing import CliRunner

from protean import Aggregate
from protean.cli import app
from protean.domain import Domain
from protean.fields import field, timestamp
from protean.ir import SCHEMA_PATH
from protean.ir.builder import IRBuilder
from protean.ir.diff import diff_ir

pytestmark = pytest.mark.no_test_domain


class Account(Aggregate):
    name: str | None = field(max_length=50, default=None)
    created_at: datetime.datetime = timestamp(on="create")
    updated_at: datetime.datetime = timestamp(on="save")
    closed_at: datetime.datetime | None = None


def stamp_actor(aggregate):
    pass


def stamp_tenant(aggregate):
    pass


def add_request_id(command):
    return {}


def add_trace(event, aggregate):
    return {}


class CallableEnricher:
    def __call__(self, aggregate):
        pass


def _domain(*, aggregate=(), command=(), event=()):
    domain = Domain(name="Test")
    domain.register(Account)
    for fn in aggregate:
        domain.register_aggregate_enricher(fn)
    for fn in command:
        domain.register_command_enricher(fn)
    for fn in event:
        domain.register_event_enricher(fn)
    domain.init(traverse=False)
    return domain


def _build(**enrichers):
    domain = _domain(**enrichers)
    ir = IRBuilder(domain).build()
    domain.close()
    return ir


def _account_fields(ir):
    cluster = ir["clusters"][f"{__name__}.Account"]
    return cluster["aggregate"]["fields"]


def _schema():
    return json.loads(SCHEMA_PATH.read_text())


REMOVED_KEYS = ("auto_now", "auto_now_add", "deprecated_pickled")


def _property_names(node):
    """Yield each property name that a JSON schema declares at any depth."""
    if isinstance(node, dict):
        yield from node.get("properties", {})
        for value in node.values():
            yield from _property_names(value)
    elif isinstance(node, list):
        for value in node:
            yield from _property_names(value)


class TestTimeRoles:
    def test_each_time_role_is_recorded_under_timestamp(self):
        fields = _account_fields(_build())
        assert fields["created_at"]["timestamp"] == "create"
        assert fields["updated_at"]["timestamp"] == "save"

    def test_a_plain_temporal_field_carries_no_time_role(self):
        closed_at = _account_fields(_build())["closed_at"]
        assert closed_at == {"kind": "standard", "type": "DateTime", "nullable": True}

    def test_no_entry_holds_a_removed_key(self):
        ir = _build()
        assert {"created_at", "updated_at"} <= set(_account_fields(ir))
        text = json.dumps(ir)
        assert [key for key in REMOVED_KEYS if f'"{key}"' in text] == []
        jsonschema.validate(ir, _schema())

    def test_the_schema_declares_no_removed_key(self):
        names = set(_property_names(_schema()))
        assert "timestamp" in names
        assert names.isdisjoint(REMOVED_KEYS)

    def test_adding_a_time_role_shows_in_the_diff(self):
        left = _build()
        right = copy.deepcopy(left)
        _account_fields(right)["closed_at"]["timestamp"] = "save"

        result = diff_ir(left, right)

        cluster_delta = result["clusters"]["changed"][f"{__name__}.Account"]
        field_delta = cluster_delta["aggregate"]["fields"]["changed"]["closed_at"]
        assert field_delta == {"timestamp": {"left": None, "right": "save"}}
        assert result["summary"]["has_changes"] is True


class TestEnrichersSection:
    def test_section_is_absent_without_enrichers(self):
        assert "enrichers" not in _build()

    def test_each_kind_is_listed_by_qualified_name(self):
        ir = _build(
            aggregate=[stamp_actor], command=[add_request_id], event=[add_trace]
        )
        assert ir["enrichers"] == {
            "aggregate": [f"{__name__}.stamp_actor"],
            "command": [f"{__name__}.add_request_id"],
            "event": [f"{__name__}.add_trace"],
        }

    def test_a_kind_without_enrichers_is_left_out(self):
        ir = _build(aggregate=[stamp_actor])
        assert ir["enrichers"] == {"aggregate": [f"{__name__}.stamp_actor"]}

    def test_registration_order_is_kept(self):
        ir = _build(aggregate=[stamp_tenant, stamp_actor])
        assert ir["enrichers"]["aggregate"] == [
            f"{__name__}.stamp_tenant",
            f"{__name__}.stamp_actor",
        ]

    def test_a_callable_object_is_named_by_its_class(self):
        ir = _build(aggregate=[CallableEnricher()])
        assert ir["enrichers"]["aggregate"] == [f"{__name__}.CallableEnricher"]

    def test_enrichers_change_the_checksum(self):
        assert _build()["checksum"] != _build(aggregate=[stamp_actor])["checksum"]

    def test_ir_with_enrichers_and_time_roles_validates_against_the_schema(self):
        ir = _build(
            aggregate=[stamp_actor], command=[add_request_id], event=[add_trace]
        )
        jsonschema.validate(ir, _schema())


class TestSchemaRejectsMalformedEntries:
    def _errors(self, ir):
        validator = jsonschema.Draft202012Validator(_schema())
        return list(validator.iter_errors(ir))

    @pytest.mark.parametrize(
        ("enrichers", "path", "value"),
        [
            ({}, ("updated_at", "timestamp"), "yes"),
            ({"aggregate": [stamp_actor]}, ("enrichers", "query"), ["app.stamp"]),
            ({"aggregate": [stamp_actor]}, ("enrichers", "command"), []),
        ],
        ids=[
            "unknown-time-role",
            "unknown-enricher-kind",
            "empty-enricher-list",
        ],
    )
    def test_a_malformed_entry_is_rejected(self, enrichers, path, value):
        ir = _build(**enrichers)
        parent, key = path
        target = (
            ir["enrichers"] if parent == "enrichers" else _account_fields(ir)[parent]
        )
        target[key] = value
        assert self._errors(ir)


class TestEnricherDiff:
    def test_no_enricher_change_reports_nothing(self):
        ir = _build(aggregate=[stamp_actor])
        result = diff_ir(ir, copy.deepcopy(ir))
        assert result["enrichers"] == {}
        assert result["summary"]["has_changes"] is False

    def test_adding_an_enricher_shows_in_the_diff(self):
        result = diff_ir(_build(), _build(aggregate=[stamp_actor]))
        assert result["enrichers"]["changed"] == {
            "aggregate": {"left": None, "right": [f"{__name__}.stamp_actor"]}
        }
        assert result["summary"]["has_changes"] is True

    def test_removing_an_enricher_shows_in_the_diff(self):
        result = diff_ir(_build(event=[add_trace]), _build())
        assert result["enrichers"]["changed"] == {
            "event": {"left": [f"{__name__}.add_trace"], "right": None}
        }

    def test_reordering_enrichers_shows_in_the_diff(self):
        result = diff_ir(
            _build(aggregate=[stamp_actor, stamp_tenant]),
            _build(aggregate=[stamp_tenant, stamp_actor]),
        )
        assert result["enrichers"]["changed"] == {
            "aggregate": {
                "left": [f"{__name__}.stamp_actor", f"{__name__}.stamp_tenant"],
                "right": [f"{__name__}.stamp_tenant", f"{__name__}.stamp_actor"],
            }
        }
        assert result["summary"]["has_changes"] is True

    def test_text_diff_prints_the_enricher_change(self, tmp_path):
        left = tmp_path / "left.json"
        right = tmp_path / "right.json"
        left.write_text(json.dumps(_build()), encoding="utf-8")
        right.write_text(json.dumps(_build(aggregate=[stamp_actor])), encoding="utf-8")

        result = CliRunner().invoke(
            app, ["ir", "diff", "--left", str(left), "--right", str(right)]
        )

        output = " ".join(result.output.split())
        assert "Enrichers" in output
        assert f"aggregate: none → {__name__}.stamp_actor" in output

    def test_text_diff_keeps_square_brackets_in_domain_values(self, tmp_path):
        left = tmp_path / "left.json"
        right = tmp_path / "right.json"
        ir = _build()
        left.write_text(json.dumps(ir), encoding="utf-8")
        ir["domain"]["name"] = "Shop[red]Front"
        right.write_text(json.dumps(ir), encoding="utf-8")

        result = CliRunner().invoke(
            app, ["ir", "diff", "--left", str(left), "--right", str(right)]
        )

        output = " ".join(result.output.split())
        assert "name: Test → Shop[red]Front" in output
