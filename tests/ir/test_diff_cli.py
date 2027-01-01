import copy
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from protean import Aggregate, DatabaseModel, Domain, ValueObject
from protean.cli import app
from protean.exceptions import ConfigurationError
from protean.fields import field
from protean.ir.builder import IRBuilder
from protean.ir.diff import classify_changes, diff_ir
from tests.ir.support.git_repo import commit_ir
from tests.ir.support.type_namespace import field_namespace
from tests.shared import close_support_domains

pytestmark = pytest.mark.usefixtures("isolated_git")

runner = CliRunner()

HASH_A = "sha256:" + "a" * 64
HASH_B = "sha256:" + "b" * 64


@pytest.fixture(autouse=True)
def close_test7_domains():
    """Close each domain under ``support/domains`` a test or a CLI call left open.

    The test7 classes take their domain from the folder, so an open domain
    keeps them, and the next test that loads test7 raises.
    """
    yield
    close_support_domains()


def _write_ir(tmp_path, filename, ir_dict):
    path = tmp_path / filename
    path.write_text(json.dumps(ir_dict, indent=2), encoding="utf-8")
    return str(path)


_TEST7_DOMAIN = str(
    Path(__file__).parent.parent / "support" / "domains" / "test7" / "publishing7.py"
)


def _minimal_ir(**overrides):
    ir = {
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
        "flows": {"domain_services": {}, "process_managers": {}, "subscribers": {}},
        "generated_at": "2026-01-01T00:00:00",
        "ir_version": "0.1.0",
        "projections": {},
    }
    ir.update(overrides)
    return ir


def _make_cluster(
    name, fields=None, events=None, commands=None, event_handlers=None, **extra
):
    cluster = {
        "aggregate": {
            "element_type": "AGGREGATE",
            "fields": fields or {},
            "fqn": f"app.{name}",
            "identity_field": "id",
            "invariants": {"post": [], "pre": []},
            "module": "app",
            "name": name,
            "options": {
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
        "event_handlers": event_handlers or {},
        "events": events or {},
        "repositories": {},
        "value_objects": {},
    }
    cluster.update(extra)
    return cluster


@pytest.fixture()
def ir_pair(tmp_path):
    from tests.ir.elements import build_cluster_test_domain, build_handler_test_domain

    ir1 = IRBuilder(build_cluster_test_domain()).build()
    ir2 = IRBuilder(build_handler_test_domain()).build()

    return (
        _write_ir(tmp_path, "left.json", ir1),
        _write_ir(tmp_path, "right.json", ir2),
    )


@pytest.fixture()
def identical_pair(tmp_path):
    from tests.ir.elements import build_cluster_test_domain

    ir = IRBuilder(build_cluster_test_domain()).build()

    return (
        _write_ir(tmp_path, "left.json", ir),
        _write_ir(tmp_path, "right.json", ir),
    )


@pytest.mark.no_test_domain
class TestDiffJSON:
    def test_json_output_is_valid(self, ir_pair):
        left, right = ir_pair
        result = runner.invoke(
            app, ["ir", "diff", "-l", left, "-r", right, "-f", "json"]
        )
        assert result.exit_code in (1, 3)
        parsed = json.loads(result.output)
        assert "summary" in parsed
        assert "clusters" in parsed
        assert parsed["summary"]["has_changes"] is True

    def test_json_no_changes(self, identical_pair):
        left, right = identical_pair
        result = runner.invoke(
            app, ["ir", "diff", "-l", left, "-r", right, "-f", "json"]
        )
        parsed = json.loads(result.output)
        assert parsed["summary"]["has_changes"] is False
        assert result.exit_code == 0


@pytest.mark.no_test_domain
class TestDiffText:
    def test_text_output_no_changes(self, identical_pair):
        left, right = identical_pair
        result = runner.invoke(app, ["ir", "diff", "-l", left, "-r", right])
        assert result.exit_code == 0
        assert "No changes" in result.output
        assert "Avro compatibility" not in result.output

    def test_text_is_default_format(self, ir_pair):
        left, right = ir_pair
        result = runner.invoke(app, ["ir", "diff", "-l", left, "-r", right])
        assert result.exit_code in (1, 3)
        assert "IR Diff" in result.output
        with pytest.raises(json.JSONDecodeError):
            json.loads(result.output)


@pytest.mark.no_test_domain
class TestAvroNeutralBreaksAreNamed:
    """An event-sourced aggregate cannot replay its stored events after its stream category or identity field moves, or after it drops an ``@apply`` handler.

    Each break changes no payload byte, so the Avro verdict stays FULL.
    """

    @staticmethod
    def _es_ir(stream_category="order", identity_field="id", apply_handlers=None):
        return _minimal_ir(
            clusters={
                "app.Order": {
                    "aggregate": {
                        "element_type": "AGGREGATE",
                        "fields": {"id": {"kind": "standard", "type": "String"}},
                        "fqn": "app.Order",
                        "identity_field": identity_field,
                        "invariants": {"post": [], "pre": []},
                        "module": "app",
                        "name": "Order",
                        "options": {
                            "auto_add_id_field": True,
                            "fact_events": False,
                            "is_event_sourced": True,
                            "limit": 100,
                            "provider": "default",
                            "schema_name": None,
                            "stream_category": stream_category,
                        },
                        "apply_handlers": (
                            {"app.OrderPlaced": "on_placed"}
                            if apply_handlers is None
                            else apply_handlers
                        ),
                    },
                    "application_services": {},
                    "command_handlers": {},
                    "commands": {},
                    "database_models": {},
                    "entities": {},
                    "event_handlers": {},
                    "events": {},
                    "repositories": {},
                    "value_objects": {},
                }
            }
        )

    def _run(self, tmp_path, left_ir, right_ir):
        left = _write_ir(tmp_path, "left.json", left_ir)
        right = _write_ir(tmp_path, "right.json", right_ir)
        return runner.invoke(app, ["ir", "diff", "-l", left, "-r", right])

    def test_a_moved_stream_category_is_named(self, tmp_path):
        result = self._run(
            tmp_path, self._es_ir(), self._es_ir(stream_category="orders")
        )
        assert result.exit_code == 1
        flat = " ".join(result.output.split())
        assert "Breaking Changes" in flat
        assert "Stream category changed" in flat
        assert "Avro compatibility: FULL" in flat
        assert "breaks FORWARD" not in flat
        assert "breaks BACKWARD" not in flat

    def test_a_moved_identity_field_is_named(self, tmp_path):
        left = self._es_ir()
        left["clusters"]["app.Order"]["aggregate"]["fields"]["ref"] = {
            "kind": "standard",
            "type": "String",
        }
        right = self._es_ir(identity_field="ref")
        right["clusters"]["app.Order"]["aggregate"]["fields"]["ref"] = {
            "kind": "standard",
            "type": "String",
        }
        result = self._run(tmp_path, left, right)
        assert result.exit_code == 1
        assert "Identity field changed" in " ".join(result.output.split())

    def test_a_dropped_apply_handler_is_named(self, tmp_path):
        result = self._run(tmp_path, self._es_ir(), self._es_ir(apply_handlers={}))
        assert result.exit_code == 1
        assert "dropped its @apply handler" in " ".join(result.output.split())

    def test_an_unchanged_domain_names_nothing(self, tmp_path):
        result = self._run(tmp_path, self._es_ir(), self._es_ir())
        assert result.exit_code == 0
        assert "Breaking Changes" not in result.output


@pytest.mark.no_test_domain
class TestDiffTextNamesEachKindOfChange:
    @pytest.mark.parametrize(
        "left_clusters, right_clusters, exit_code",
        [
            ({}, {"app.Order": _make_cluster("Order")}, 3),
            ({"app.Order": _make_cluster("Order")}, {}, 1),
        ],
        ids=["added", "removed"],
    )
    def test_text_shows_cluster(
        self, tmp_path, left_clusters, right_clusters, exit_code
    ):
        left = _write_ir(tmp_path, "left.json", _minimal_ir(clusters=left_clusters))
        right = _write_ir(tmp_path, "right.json", _minimal_ir(clusters=right_clusters))
        result = runner.invoke(app, ["ir", "diff", "-l", left, "-r", right])
        assert result.exit_code == exit_code
        assert "Clusters" in result.output
        assert "Order" in result.output

    def test_text_shows_field_changes(self, tmp_path):
        left_cluster = _make_cluster(
            "Order",
            fields={
                "name": {"kind": "standard", "type": "String", "max_length": 100},
                "legacy": {"kind": "standard", "type": "String"},
            },
        )
        right_cluster = _make_cluster(
            "Order",
            fields={
                "name": {"kind": "standard", "type": "String", "max_length": 200},
                "email": {"kind": "standard", "type": "String", "required": True},
            },
        )
        left = _write_ir(
            tmp_path, "left.json", _minimal_ir(clusters={"app.Order": left_cluster})
        )
        right = _write_ir(
            tmp_path, "right.json", _minimal_ir(clusters={"app.Order": right_cluster})
        )
        result = runner.invoke(app, ["ir", "diff", "-l", left, "-r", right])
        output = result.output
        assert "field: email" in output  # added
        assert "field: legacy" in output  # removed
        assert "max_length" in output  # changed

    def test_text_shows_option_changes(self, tmp_path):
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
        left_cluster = _make_cluster("Order")
        left_cluster["aggregate"]["options"] = left_opts
        right_cluster = _make_cluster("Order")
        right_cluster["aggregate"]["options"] = right_opts
        left = _write_ir(
            tmp_path, "left.json", _minimal_ir(clusters={"app.Order": left_cluster})
        )
        right = _write_ir(
            tmp_path, "right.json", _minimal_ir(clusters={"app.Order": right_cluster})
        )
        result = runner.invoke(app, ["ir", "diff", "-l", left, "-r", right])
        assert "option" in result.output
        assert "is_event_sourced" in result.output

    @pytest.mark.parametrize(
        "left_handlers, right_handlers",
        [
            ({}, {"Test.OrderPlaced.v1": ["on_placed"]}),
            ({"Test.OrderPlaced.v1": ["on_placed"]}, {}),
        ],
        ids=["added", "removed"],
    )
    def test_text_shows_handler_wiring_changes(
        self, tmp_path, left_handlers, right_handlers
    ):
        eh_left = {
            "element_type": "EVENT_HANDLER",
            "fqn": "app.OrderHandler",
            "handlers": left_handlers,
            "module": "app",
            "name": "OrderHandler",
            "part_of": "app.Order",
        }
        eh_right = dict(eh_left, handlers=right_handlers)
        left_cluster = _make_cluster(
            "Order", event_handlers={"app.OrderHandler": eh_left}
        )
        right_cluster = _make_cluster(
            "Order", event_handlers={"app.OrderHandler": eh_right}
        )
        left = _write_ir(
            tmp_path, "left.json", _minimal_ir(clusters={"app.Order": left_cluster})
        )
        right = _write_ir(
            tmp_path, "right.json", _minimal_ir(clusters={"app.Order": right_cluster})
        )
        result = runner.invoke(app, ["ir", "diff", "-l", left, "-r", right])
        assert "handles" in result.output

    @pytest.mark.parametrize(
        "left_invariants, right_invariants, line",
        [
            (
                {"pre": [], "post": []},
                {"pre": [], "post": [{"name": "total_positive", "hash": HASH_A}]},
                "+ invariant (post): total_positive",
            ),
            (
                {"pre": [{"name": "check_stock", "hash": HASH_A}], "post": []},
                {"pre": [], "post": []},
                "- invariant (pre): check_stock",
            ),
            (
                {"pre": [{"name": "check_stock", "hash": HASH_A}], "post": []},
                {"pre": [{"name": "check_stock", "hash": HASH_B}], "post": []},
                "~ invariant (pre): check_stock",
            ),
            (
                {"pre": [], "post": [{"name": "total_positive", "hash": HASH_A}]},
                {"pre": [], "post": [{"name": "total_positive", "hash": HASH_B}]},
                "~ invariant (post): total_positive",
            ),
            (
                {"pre": ["check_stock"], "post": []},
                {"pre": [], "post": []},
                "- invariant (pre): check_stock",
            ),
        ],
        ids=["added", "removed", "changed-pre", "changed-post", "name-string"],
    )
    def test_text_shows_invariant_changes(
        self, tmp_path, left_invariants, right_invariants, line
    ):
        left_cluster = _make_cluster("Order")
        left_cluster["aggregate"]["invariants"] = left_invariants
        right_cluster = _make_cluster("Order")
        right_cluster["aggregate"]["invariants"] = right_invariants
        left = _write_ir(
            tmp_path, "left.json", _minimal_ir(clusters={"app.Order": left_cluster})
        )
        right = _write_ir(
            tmp_path, "right.json", _minimal_ir(clusters={"app.Order": right_cluster})
        )
        result = runner.invoke(app, ["ir", "diff", "-l", left, "-r", right])
        assert line in result.output.replace("\n", " ")

    def test_json_shows_a_changed_invariant_hash(self, tmp_path):
        left_cluster = _make_cluster("Order")
        left_cluster["aggregate"]["invariants"] = {
            "pre": [],
            "post": [{"name": "total_positive", "hash": HASH_A}],
        }
        right_cluster = _make_cluster("Order")
        right_cluster["aggregate"]["invariants"] = {
            "pre": [],
            "post": [{"name": "total_positive", "hash": HASH_B}],
        }
        left = _write_ir(
            tmp_path, "left.json", _minimal_ir(clusters={"app.Order": left_cluster})
        )
        right = _write_ir(
            tmp_path, "right.json", _minimal_ir(clusters={"app.Order": right_cluster})
        )
        result = runner.invoke(
            app, ["ir", "diff", "-l", left, "-r", right, "-f", "json"]
        )
        data = json.loads(result.output)
        inv = data["clusters"]["changed"]["app.Order"]["aggregate"]["invariants"]
        assert inv == {
            "post": {"changed": {"total_positive": {"left": HASH_A, "right": HASH_B}}}
        }

    @pytest.mark.parametrize(
        "left_types, right_types, exit_code",
        [
            ([], ["Test.OrderPlaced.v1"], 3),
            (
                ["Test.OrderPlaced.v1", "Test.OrderShipped.v1"],
                ["Test.OrderPlaced.v1"],
                1,
            ),
        ],
        ids=["added", "removed"],
    )
    def test_text_shows_contract_changes(
        self, tmp_path, left_types, right_types, exit_code
    ):
        def contracts(types):
            return {
                "events": [
                    {"__type__": t, "fqn": "app." + t.split(".")[1]} for t in types
                ]
            }

        left = _write_ir(
            tmp_path, "left.json", _minimal_ir(contracts=contracts(left_types))
        )
        right = _write_ir(
            tmp_path, "right.json", _minimal_ir(contracts=contracts(right_types))
        )
        result = runner.invoke(app, ["ir", "diff", "-l", left, "-r", right])
        assert result.exit_code == exit_code
        assert "Contracts" in result.output
        assert "published event" in result.output
        assert ("Breaking" in result.output) is (exit_code == 1)

    def test_text_shows_diagnostic_changes(self, tmp_path):
        left = _write_ir(
            tmp_path,
            "left.json",
            _minimal_ir(
                diagnostics=[
                    {
                        "code": "UNUSED_COMMAND",
                        "element": "app.PlaceOrder",
                        "level": "warning",
                        "message": "No handler",
                    }
                ]
            ),
        )
        right = _write_ir(
            tmp_path,
            "right.json",
            _minimal_ir(
                diagnostics=[
                    {
                        "code": "UNHANDLED_EVENT",
                        "element": "app.OrderPlaced",
                        "level": "warning",
                        "message": "No handler",
                    }
                ]
            ),
        )
        result = runner.invoke(app, ["ir", "diff", "-l", left, "-r", right])
        assert "Diagnostics" in result.output
        assert "resolved" in result.output

    def test_text_shows_domain_config_changes(self, tmp_path):
        left_ir = _minimal_ir()
        right_ir = _minimal_ir()
        right_ir["domain"]["event_processing"] = "async"
        left = _write_ir(tmp_path, "left.json", left_ir)
        right = _write_ir(tmp_path, "right.json", right_ir)
        result = runner.invoke(app, ["ir", "diff", "-l", left, "-r", right])
        assert "Domain Config" in result.output
        assert "event_processing" in result.output

    def test_text_shows_projection_changes(self, tmp_path):
        proj_group = {
            "projection": {
                "element_type": "PROJECTION",
                "fields": {},
                "fqn": "app.Dashboard",
                "module": "app",
                "name": "Dashboard",
            },
            "projectors": {},
            "queries": {},
            "query_handlers": {},
        }
        left = _write_ir(tmp_path, "left.json", _minimal_ir())
        right = _write_ir(
            tmp_path,
            "right.json",
            _minimal_ir(projections={"app.Dashboard": proj_group}),
        )
        result = runner.invoke(app, ["ir", "diff", "-l", left, "-r", right])
        assert "Projections" in result.output
        assert "Dashboard" in result.output

    def test_text_shows_flow_changes(self, tmp_path):
        subscriber = {
            "element_type": "SUBSCRIBER",
            "fqn": "app.PaymentSub",
            "module": "app",
            "name": "PaymentSub",
            "broker": "default",
            "stream": "payments",
        }
        left = _write_ir(tmp_path, "left.json", _minimal_ir())
        right = _write_ir(
            tmp_path,
            "right.json",
            _minimal_ir(
                flows={
                    "domain_services": {},
                    "process_managers": {},
                    "subscribers": {"app.PaymentSub": subscriber},
                }
            ),
        )
        result = runner.invoke(app, ["ir", "diff", "-l", left, "-r", right])
        assert "Flows" in result.output
        assert "PaymentSub" in result.output

    def test_text_shows_event_subsection_changes(self, tmp_path):
        event = {
            "__type__": "Test.OrderPlaced.v1",
            "__version__": 1,
            "element_type": "EVENT",
            "fields": {},
            "fqn": "app.OrderPlaced",
            "is_fact_event": False,
            "module": "app",
            "name": "OrderPlaced",
            "part_of": "app.Order",
        }
        left = _write_ir(
            tmp_path,
            "left.json",
            _minimal_ir(clusters={"app.Order": _make_cluster("Order")}),
        )
        right = _write_ir(
            tmp_path,
            "right.json",
            _minimal_ir(
                clusters={
                    "app.Order": _make_cluster(
                        "Order", events={"app.OrderPlaced": event}
                    )
                }
            ),
        )
        result = runner.invoke(app, ["ir", "diff", "-l", left, "-r", right])
        assert "events" in result.output
        assert "OrderPlaced" in result.output


@pytest.mark.no_test_domain
class TestDiffExitCodes:
    def test_exit_1_when_breaking_changes(self, tmp_path):
        left = _write_ir(
            tmp_path,
            "left.json",
            _minimal_ir(
                contracts={
                    "events": [
                        {
                            "__type__": "Test.OrderPlaced.v1",
                            "fqn": "app.OrderPlaced",
                            "type": "Test.OrderPlaced.v1",
                        }
                    ]
                }
            ),
        )
        right = _write_ir(tmp_path, "right.json", _minimal_ir())
        result = runner.invoke(
            app, ["ir", "diff", "-l", left, "-r", right, "-f", "json"]
        )
        assert result.exit_code == 1


def _address_ir(renamed: bool, keep_column: bool = False) -> dict:
    """Build the IR of an ``Order`` that embeds an ``Address``.

    *renamed* turns ``Address.city`` into ``town``. *keep_column* adds a
    database model that stores ``town`` under the old column name.
    """
    domain = Domain(name="Shop", root_path=".")
    attributes = (
        {"town": (str | None, field(renamed_from="city", default=None))}
        if renamed
        else {"city": (str | None, None)}
    )
    address = type(
        "Address", (ValueObject,), {"__module__": "shop", **field_namespace(attributes)}
    )
    domain.register(address)
    order = type(
        "Order",
        (Aggregate,),
        {
            "__module__": "shop",
            **field_namespace({"shipping_address": (address | None, None)}),
        },
    )
    domain.register(order)
    if keep_column:
        names = {"shipping_address_town": "shipping_address_city"}
        model = type(
            "OrderModel",
            (DatabaseModel,),
            {"__module__": "shop", **names},
            part_of=order,
            database_type="memory",
        )
        domain.register(model)
    domain.init(traverse=False)
    try:
        return IRBuilder(domain).build()
    finally:
        domain.close()


def _tags_ir(annotation: object) -> dict:
    """Build the IR of an ``Order`` whose ``tags`` field has *annotation*."""
    domain = Domain(name="Shop", root_path=".")
    order = type(
        "Order",
        (Aggregate,),
        {"__module__": "shop", "__annotations__": {"tags": annotation}},
    )
    domain.register(order)
    domain.init(traverse=False)
    try:
        return IRBuilder(domain).build()
    finally:
        domain.close()


@pytest.mark.no_test_domain
class TestDiffReportsStoredDataBreaks:
    @staticmethod
    def _diff(tmp_path, left, right):
        result = runner.invoke(
            app,
            [
                "ir",
                "diff",
                "--left",
                _write_ir(tmp_path, "left.json", left),
                "--right",
                _write_ir(tmp_path, "right.json", right),
            ],
        )
        return result.exit_code, " ".join(result.output.split())

    def test_a_changed_stored_name_exits_1(self, tmp_path):
        def build(**names: str) -> dict:
            model = {
                "element": "app.Order",
                "element_type": "DATABASE_MODEL",
                "part_of": "app.Order",
                **({"stored_names": names} if names else {}),
            }
            cluster = _make_cluster(
                "Order",
                fields={"email": {"kind": "standard", "type": "String"}},
                database_models={"app.OrderModel": model},
            )
            return _minimal_ir(clusters={"app.Order": cluster}, ir_version="0.5.0")

        code, output = self._diff(tmp_path, build(), build(email="email_address"))
        assert code == 1
        assert "changes its stored name from 'email' to 'email_address'" in output

    def test_a_renamed_value_object_attribute_exits_1(self, tmp_path):
        code, output = self._diff(tmp_path, _address_ir(False), _address_ir(True))
        assert code == 1
        assert "from 'shipping_address_city' to 'shipping_address_town'" in output
        assert "in AGGREGATE 'shop.Order'" in output

    def test_a_model_that_keeps_the_column_makes_the_rename_safe(self, tmp_path):
        left, right = _address_ir(False), _address_ir(True, keep_column=True)
        code, output = self._diff(tmp_path, left, right)
        assert code == 3
        assert "Breaking Changes" not in output

        report = classify_changes(diff_ir(left, right), left, right)
        assert ("shop.Order", "field_renamed") in {
            (c.element_fqn, c.change_type) for c in report.safe_changes
        }

    def test_equal_entries_of_an_aggregate_that_drop_none_exit_1(self, tmp_path):
        """The older entry means ``None`` is accepted, and the newer one refuses it."""

        def build(ir_version: str) -> dict:
            fields = {"note": {"kind": "standard", "type": "String"}}
            clusters = {"app.Order": _make_cluster("Order", fields=fields)}
            return _minimal_ir(clusters=clusters, ir_version=ir_version)

        left, right = build("0.4.0"), build("0.5.0")
        assert diff_ir(left, right)["summary"]["has_changes"] is False

        code, output = self._diff(tmp_path, left, right)
        assert code == 1
        assert "No changes detected" not in output
        assert "Field 'note' no longer accepts None in AGGREGATE 'app.Order'" in output

    def _diff_field(self, tmp_path, left: dict, right: dict):
        def build(options: dict) -> dict:
            fields = {"code": {"kind": "standard", "type": "String", **options}}
            return _minimal_ir(
                clusters={"app.Order": _make_cluster("Order", fields=fields)}
            )

        return self._diff(tmp_path, build(left), build(right))

    def test_a_stricter_check_exits_1_and_prints_its_message(self, tmp_path):
        code, output = self._diff_field(
            tmp_path, {"max_length": 100}, {"max_length": 50}
        )
        assert code == 1
        assert (
            "! Field 'code' changes max_length from 100 to 50 in AGGREGATE "
            "'app.Order'. Stored data that breaks the new rule needs a data migration"
        ) in output

    def test_a_looser_check_exits_3(self, tmp_path):
        code, output = self._diff_field(
            tmp_path, {"max_length": 100}, {"max_length": 200}
        )
        assert code == 3
        assert "Breaking Changes" not in output

    @pytest.mark.parametrize("pattern", ["[a-z]+", "[/a]+", "^:x:[a-z]+$"])
    def test_a_pattern_with_markup_or_an_emoji_code_prints_as_declared(
        self, tmp_path, pattern
    ):
        code, output = self._diff_field(tmp_path, {}, {"pattern": pattern})
        assert code == 1
        assert f"! Field 'code' adds pattern '{pattern}' in AGGREGATE" in output
        assert f"~ field code.pattern: None → {pattern}" in output

    def test_an_item_type_that_drops_none_exits_1(self, tmp_path):
        code, output = self._diff(
            tmp_path, _tags_ir(list[str | None]), _tags_ir(list[str])
        )
        assert code == 1
        assert "Field 'tags' no longer accepts None as an item" in output


class TestDiffRefusesRemovalVersionWrittenAsANumber:
    """A JSON parser reads the number 0.20 as 0.2, so a removal version written as a number loses its trailing zero."""

    _DEPRECATED = {"since": "0.15", "removal": 0.2}

    @staticmethod
    def _event(**extra):
        return {
            "__type__": "Test.OrderPlaced.v1",
            "fqn": "app.OrderPlaced",
            "type": "Test.OrderPlaced.v1",
            **extra,
        }

    @staticmethod
    def _order_ir(fields):
        return _minimal_ir(
            clusters={"app.Order": _make_cluster("Order", fields=fields)}
        )

    @staticmethod
    def _legacy_field(deprecated):
        return {"kind": "standard", "type": "String", "deprecated": deprecated}

    def _run(self, tmp_path, left_ir, right_ir):
        left = _write_ir(tmp_path, "left.json", left_ir)
        right = _write_ir(tmp_path, "right.json", right_ir)
        result = runner.invoke(
            app, ["ir", "diff", "-l", left, "-r", right, "-f", "json"]
        )
        # Rich wraps the error at the terminal width, so the comparison drops
        # the line breaks.
        return result, " ".join(result.output.split())

    def _assert_refused(self, result, output, subject, side="left"):
        assert result.exit_code == 2
        assert result.stdout == ""
        assert not isinstance(result.exception, ConfigurationError)
        assert (
            f"Error: The `removal` version of {subject} in the {side} IR is 0.2"
        ) in output
        assert '"removal": "0.20"' in output
        assert "Fix that IR file by hand, or regenerate it." in output

    def test_removed_published_event(self, tmp_path):
        result, output = self._run(
            tmp_path,
            _minimal_ir(
                contracts={"events": [self._event(deprecated=self._DEPRECATED)]}
            ),
            _minimal_ir(),
        )
        self._assert_refused(result, output, "published event 'Test.OrderPlaced.v1'")

    def test_removed_field_of_published_event(self, tmp_path):
        legacy = self._legacy_field(self._DEPRECATED)
        result, output = self._run(
            tmp_path,
            _minimal_ir(contracts={"events": [self._event(fields={"legacy": legacy})]}),
            _minimal_ir(contracts={"events": [self._event(fields={})]}),
        )
        self._assert_refused(
            result,
            output,
            "field 'legacy' of published event 'Test.OrderPlaced.v1'",
        )

    def test_removed_field_of_aggregate(self, tmp_path):
        result, output = self._run(
            tmp_path,
            self._order_ir({"legacy": self._legacy_field(self._DEPRECATED)}),
            self._order_ir({}),
        )
        self._assert_refused(result, output, "field 'legacy' of AGGREGATE 'app.Order'")

    def test_unchanged_field(self, tmp_path):
        fields = {"legacy": self._legacy_field(self._DEPRECATED)}
        result, output = self._run(
            tmp_path, self._order_ir(fields), self._order_ir(fields)
        )
        self._assert_refused(result, output, "field 'legacy' of AGGREGATE 'app.Order'")

    def test_field_in_the_right_ir(self, tmp_path):
        legacy = self._legacy_field({"since": "0.15", "removal": "0.20"})
        result, output = self._run(
            tmp_path,
            self._order_ir({"legacy": legacy}),
            self._order_ir({"legacy": self._legacy_field(self._DEPRECATED)}),
        )
        self._assert_refused(
            result, output, "field 'legacy' of AGGREGATE 'app.Order'", side="right"
        )

    def test_removal_version_written_as_a_string_is_classified(self, tmp_path):
        legacy = self._legacy_field({"since": "0.15", "removal": "0.20"})
        result, output = self._run(
            tmp_path, self._order_ir({"legacy": legacy}), self._order_ir({})
        )
        assert result.exit_code == 1
        assert "Error:" not in output
        assert json.loads(result.output)["summary"]["has_changes"] is True


_DUE = {"since": "2.0", "removal": "2.3"}

# Each file names the release that the removal is due in.
_VERSION_SOURCES = {
    "pyproject.toml": '[project]\nname = "shop"\nversion = "2.3"\n',
    ".protean/config.toml": (
        'current_version = "2.3"\ncurrent-version = "2.3"\n'
        '[compatibility]\ncurrent_version = "2.3"\ncurrent-version = "2.3"\n'
    ),
}

_CHILD_SECTIONS = {
    "entity": "entities",
    "value object": "value_objects",
    "command": "commands",
    "database model": "database_models",
}


def _deprecated_removal(kind):
    """Return an IR with one deprecated entry, and the same IR without it."""
    event = {
        "__type__": "Test.OrderPlaced.v1",
        "__version__": 1,
        "element_type": "EVENT",
        "fields": {},
        "fqn": "app.OrderPlaced",
        "name": "OrderPlaced",
    }
    contract = {"fqn": "app.OrderPlaced", "type": "Test.OrderPlaced.v1", "fields": {}}
    legacy = {"legacy": {"kind": "standard", "type": "String", "deprecated": _DUE}}

    def ir(fields=None, events=None, contracts=()):
        return _minimal_ir(
            clusters={"app.Order": _make_cluster("Order", fields, events)},
            contracts={"events": list(contracts)},
        )

    if kind == "field":
        return ir(legacy), ir()
    if kind in _CHILD_SECTIONS:
        entry = {"element_type": "ELEMENT", "fields": {}, "deprecated": _DUE}
        left = ir()
        left["clusters"]["app.Order"][_CHILD_SECTIONS[kind]] = {"app.Old": entry}
        return left, ir()
    if kind == "aggregate":
        left = ir()
        left["clusters"]["app.Order"]["aggregate"]["deprecated"] = _DUE
        return left, _minimal_ir()
    if kind == "projection":
        view = {"element_type": "PROJECTION", "fields": {}, "deprecated": _DUE}
        left = ir()
        left["projections"] = {"app.View": {"projection": view}}
        return left, ir()
    deprecated = {"app.OrderPlaced": {**event, "deprecated": _DUE}}
    if kind == "event":
        return ir(events=deprecated), ir()
    if kind == "published event":
        return ir(events=deprecated, contracts=[{**contract, "deprecated": _DUE}]), ir()
    assert kind == "published event field"
    return (
        ir(
            events={"app.OrderPlaced": {**event, "fields": legacy}},
            contracts=[{**contract, "fields": legacy}],
        ),
        ir(events={"app.OrderPlaced": event}, contracts=[contract]),
    )


@pytest.mark.no_test_domain
@pytest.mark.parametrize(
    "kind",
    [
        *("field", "event", "published event", "published event field"),
        *("aggregate", "projection", *_CHILD_SECTIONS),
    ],
)
class TestDiffCurrentVersion:
    @staticmethod
    def _diff(tmp_path, kind, *options):
        left, right = _deprecated_removal(kind)
        return runner.invoke(
            app,
            [
                *("ir", "diff"),
                *("-l", _write_ir(tmp_path, "left.json", left)),
                *("-r", _write_ir(tmp_path, "right.json", right)),
                *options,
            ],
            env={"COLUMNS": "400"},
        )

    @pytest.mark.parametrize("version", ["2.3", "2.3.0", "2.4"])
    def test_a_removal_that_is_due_is_not_breaking(self, tmp_path, kind, version):
        result = self._diff(tmp_path, kind, "--current-version", version)
        assert result.exit_code == 3
        assert "Breaking Changes" not in result.output

    def test_an_earlier_version_is_breaking(self, tmp_path, kind):
        result = self._diff(tmp_path, kind, "--current-version", "2.2")
        assert result.exit_code == 1
        assert "scheduled for removal in v2.3" in result.output
        assert "--current-version" not in result.output

    @pytest.mark.parametrize(
        "options", [(), ("--current-version", ""), ("--current-version", " ")]
    )
    def test_no_version_is_breaking_and_names_the_option(self, tmp_path, kind, options):
        result = self._diff(tmp_path, kind, *options)
        assert result.exit_code == 1
        assert "--current-version" in result.output

    def test_json_rates_both_lists_by_the_version(self, tmp_path, kind):
        result = self._diff(tmp_path, kind, "--current-version", "2.3", "-f", "json")
        assert result.exit_code == 3
        parsed = json.loads(result.output)
        assert parsed["summary"]["has_breaking_changes"] is False
        assert parsed["compatibility"]["breaking_changes"] == []
        assert len(parsed["compatibility"]["safe_changes"]) == 1
        expected = parsed["contracts"].get("expected_removals", [])
        assert len(expected) == (1 if kind.startswith("published") else 0)


@pytest.mark.no_test_domain
class TestDiffReadsTheVersionFromTheOptionOnly:
    @pytest.mark.parametrize("source", list(_VERSION_SOURCES))
    def test_a_version_in_a_file_is_ignored(self, tmp_path, monkeypatch, source):
        monkeypatch.chdir(tmp_path)
        path = tmp_path / source
        path.parent.mkdir(exist_ok=True)
        path.write_text(_VERSION_SOURCES[source], encoding="utf-8")
        left, right = _deprecated_removal("field")
        args = [
            *("ir", "diff"),
            *("-l", _write_ir(tmp_path, "left.json", left)),
            *("-r", _write_ir(tmp_path, "right.json", right)),
        ]
        assert runner.invoke(app, args).exit_code == 1
        assert runner.invoke(app, [*args, "--current-version", "2.3"]).exit_code == 3


@pytest.mark.no_test_domain
@pytest.mark.parametrize("entry", ["x", []])
def test_a_removed_entry_that_is_not_an_object_exits_2(tmp_path, entry):
    left, right = _deprecated_removal("field")
    left["clusters"]["app.Order"]["commands"] = {"app.Old": entry}
    result = runner.invoke(
        app,
        [
            *("ir", "diff"),
            *("-l", _write_ir(tmp_path, "left.json", left)),
            *("-r", _write_ir(tmp_path, "right.json", right)),
        ],
    )
    assert result.exit_code == 2
    assert "The entry of COMMAND 'app.Old' in the left IR" in (
        " ".join(result.stderr.split())
    )


@pytest.mark.no_test_domain
class TestDiffAutoBaseline:
    @pytest.fixture(autouse=True)
    def _setup(self, tmp_path):
        from tests.shared import change_working_directory_to

        self._original_path = sys.path[:]
        self._cwd = Path.cwd()
        change_working_directory_to("test7")
        self._protean_dir = tmp_path / ".protean"
        yield
        sys.path[:] = self._original_path
        os.chdir(self._cwd)

    def _live_ir(self) -> dict:
        from protean.utils.domain_discovery import derive_domain

        domain = derive_domain("publishing7.py")
        try:
            domain.init()
            return IRBuilder(domain).build()
        finally:
            domain.close()

    def test_auto_baseline_no_changes(self):
        live_ir = self._live_ir()
        self._protean_dir.mkdir(parents=True)
        (self._protean_dir / "ir.json").write_text(
            json.dumps(live_ir), encoding="utf-8"
        )

        result = runner.invoke(
            app,
            [
                "ir",
                "diff",
                "-d",
                "publishing7.py",
                "--dir",
                str(self._protean_dir),
                "-f",
                "json",
            ],
        )
        parsed = json.loads(result.output)
        assert parsed["summary"]["has_changes"] is False
        assert result.exit_code == 0

    def test_baseline_with_old_schema_url_gives_no_diff(self):
        """Protean wrote ``protean.dev`` as the ``$schema`` URL in baselines before the URL moved to the docs site."""
        live_ir = self._live_ir()
        assert live_ir["$schema"].startswith("https://docs.proteanhq.com/assets/ir/")
        baseline = dict(
            live_ir,
            **{
                "$schema": f"https://protean.dev/ir/v{live_ir['ir_version']}/schema.json"
            },
        )
        self._protean_dir.mkdir(parents=True)
        (self._protean_dir / "ir.json").write_text(
            json.dumps(baseline), encoding="utf-8"
        )

        result = runner.invoke(
            app,
            [
                "ir",
                "diff",
                "-d",
                "publishing7.py",
                "--dir",
                str(self._protean_dir),
                "-f",
                "json",
            ],
        )
        parsed = json.loads(result.output)
        assert parsed["summary"]["has_changes"] is False
        assert result.exit_code == 0

    def test_auto_baseline_detects_changes(self):
        stale_ir = self._live_ir()
        stale_ir["clusters"] = {}
        stale_ir["checksum"] = "sha256:fake"
        self._protean_dir.mkdir(parents=True)
        (self._protean_dir / "ir.json").write_text(
            json.dumps(stale_ir), encoding="utf-8"
        )

        result = runner.invoke(
            app,
            [
                "ir",
                "diff",
                "-d",
                "publishing7.py",
                "--dir",
                str(self._protean_dir),
                "-f",
                "json",
            ],
        )
        parsed = json.loads(result.output)
        assert parsed["summary"]["has_changes"] is True

    def test_auto_baseline_aborts_on_invalid_json(self):
        self._protean_dir.mkdir(parents=True)
        (self._protean_dir / "ir.json").write_text("{ bad json }", encoding="utf-8")
        result = runner.invoke(
            app,
            [
                "ir",
                "diff",
                "-d",
                "publishing7.py",
                "--dir",
                str(self._protean_dir),
            ],
        )
        assert result.exit_code == 2
        assert "Invalid JSON" in result.output

    def test_auto_baseline_text_output(self):
        live_ir = self._live_ir()
        self._protean_dir.mkdir(parents=True)
        (self._protean_dir / "ir.json").write_text(
            json.dumps(live_ir), encoding="utf-8"
        )

        result = runner.invoke(
            app,
            [
                "ir",
                "diff",
                "-d",
                "publishing7.py",
                "--dir",
                str(self._protean_dir),
            ],
        )
        assert "No changes" in result.output
        assert result.exit_code == 0


@pytest.mark.no_test_domain
class TestDiffGitBaseline:
    @pytest.fixture(autouse=True)
    def _setup(self, tmp_path):
        self._original_path = sys.path[:]
        self._cwd = Path.cwd()
        self._repo = tmp_path
        os.chdir(tmp_path)
        yield
        sys.path[:] = self._original_path
        os.chdir(self._cwd)

    def _live_ir(self) -> dict:
        from protean.utils.domain_discovery import derive_domain

        domain = derive_domain(_TEST7_DOMAIN)
        try:
            domain.init()
            return IRBuilder(domain).build()
        finally:
            domain.close()

    def _diff(self, *extra):
        return runner.invoke(
            app,
            ["ir", "diff", "-d", _TEST7_DOMAIN, "--base", "HEAD", *extra],
            env={"COLUMNS": "200"},
        )

    def test_base_head_no_changes(self):
        commit_ir(self._repo, self._live_ir())
        result = self._diff("-f", "json")
        parsed = json.loads(result.output)
        assert parsed["summary"]["has_changes"] is False
        assert result.exit_code == 0

    def test_callers_git_ignore_file_does_not_stop_the_baseline_commit(
        self, monkeypatch, tmp_path_factory
    ):
        config_home = tmp_path_factory.mktemp("xdg")
        (config_home / "git").mkdir()
        (config_home / "git" / "ignore").write_text(".protean/\n", encoding="utf-8")
        monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))
        commit_ir(self._repo, self._live_ir())
        result = self._diff("-f", "json")
        assert result.exit_code == 0

    @pytest.mark.parametrize(
        ("options", "exit_code"),
        [
            (("--current-version", "2.3"), 3),
            (("--current-version", "2.2"), 1),
            ((), 1),
        ],
    )
    def test_base_rates_a_deprecated_removal_by_the_version(self, options, exit_code):
        baseline = self._live_ir()
        assert len(baseline["clusters"]) > 0
        cluster = next(iter(baseline["clusters"].values()))
        cluster["aggregate"]["fields"]["legacy"] = {
            "kind": "standard",
            "type": "String",
            "deprecated": _DUE,
        }
        commit_ir(self._repo, baseline)
        assert self._diff(*options).exit_code == exit_code

    def test_base_custom_dir(self):
        """--dir names the directory inside the commit that holds ir.json."""
        commit_ir(self._repo, _minimal_ir(), ir_dir="custom_ir")
        result = self._diff("--dir", "custom_ir", "-f", "json")
        parsed = json.loads(result.output)
        assert parsed["summary"]["has_changes"] is True

    def test_base_event_model_format(self):
        """--base renders the event-model format over the same git loader."""
        # The baseline is empty, so every slice is added.
        commit_ir(self._repo, _minimal_ir())
        result = self._diff("--format=event-model")
        assert result.exit_code != 0
        assert "Model changes:" in result.output

    def test_base_holding_a_json_list_exits_2(self):
        commit_ir(self._repo, [])
        result = self._diff()
        assert result.exit_code == 2
        assert "'.protean/ir.json' at commit 'HEAD' is not a JSON object" in (
            " ".join(result.stderr.split())
        )
        assert result.stdout == ""


@pytest.mark.no_test_domain
class TestIRModuleGitExports:
    def test_import_git_error(self):
        from protean.ir import GitError

        assert GitError is not None
        assert issubclass(GitError, Exception)

    def test_import_load_ir_from_commit(self):
        from protean.ir import load_ir_from_commit

        assert load_ir_from_commit is not None
        assert callable(load_ir_from_commit)


@pytest.mark.no_test_domain
class TestAvroVerdictCLI:
    def _agg_ir(self, tmp_path, filename, fields):
        return _write_ir(
            tmp_path,
            filename,
            _minimal_ir(clusters={"app.Order": _make_cluster("Order", fields=fields)}),
        )

    def test_json_verdict_full_for_added_optional(self, tmp_path):
        left = self._agg_ir(tmp_path, "left.json", {})
        right = self._agg_ir(
            tmp_path, "right.json", {"note": {"kind": "standard", "type": "String"}}
        )
        result = runner.invoke(
            app, ["ir", "diff", "-l", left, "-r", right, "--format", "json"]
        )
        data = json.loads(result.output)
        assert data["compatibility"]["avro_verdict"] == "FULL"
        assert data["compatibility"]["avro_verdicts"] == {"app.Order": "FULL"}
        assert result.exit_code == 3  # non-breaking changes present

    def test_json_verdict_forward_for_added_required_no_default(self, tmp_path):
        left = self._agg_ir(tmp_path, "left.json", {})
        right = self._agg_ir(
            tmp_path,
            "right.json",
            {"amount": {"kind": "standard", "type": "Float", "required": True}},
        )
        result = runner.invoke(
            app, ["ir", "diff", "-l", left, "-r", right, "--format", "json"]
        )
        data = json.loads(result.output)
        assert data["compatibility"]["avro_verdict"] == "FORWARD"
        assert result.exit_code == 1  # breaking under strict default

    def test_json_verdict_none_for_type_change(self, tmp_path):
        left = self._agg_ir(
            tmp_path,
            "left.json",
            {"amount": {"kind": "standard", "type": "Integer", "required": True}},
        )
        right = self._agg_ir(
            tmp_path,
            "right.json",
            {"amount": {"kind": "standard", "type": "Float", "required": True}},
        )
        result = runner.invoke(
            app, ["ir", "diff", "-l", left, "-r", right, "--format", "json"]
        )
        data = json.loads(result.output)
        assert data["compatibility"]["avro_verdict"] == "NONE"

    def test_text_shows_verdict_and_direction_break(self, tmp_path):
        left = self._agg_ir(tmp_path, "left.json", {})
        right = self._agg_ir(
            tmp_path,
            "right.json",
            {"amount": {"kind": "standard", "type": "Float", "required": True}},
        )
        result = runner.invoke(
            app, ["ir", "diff", "-l", left, "-r", right], env={"COLUMNS": "200"}
        )
        assert "Avro compatibility" in result.output
        assert "FORWARD" in result.output
        # Adding a required field with no default breaks BACKWARD, and the
        # explanation line names that direction.
        assert "breaks BACKWARD" in result.output

    def test_text_full_verdict_notes_breaking_visibility_flip(self, tmp_path):
        # Unpublishing an event is a breaking change. The payload stays the
        # same, so the Avro verdict is FULL with a note.
        def _event(published):
            entry = {
                "__type__": "Test.OrderPlaced.v1",
                "__version__": 1,
                "element_type": "EVENT",
                "fields": {},
                "fqn": "app.OrderPlaced",
                "is_fact_event": False,
                "module": "app",
                "name": "OrderPlaced",
                "part_of": "app.Order",
            }
            if published:
                entry["published"] = True
            return entry

        left = _write_ir(
            tmp_path,
            "left.json",
            _minimal_ir(
                clusters={
                    "app.Order": _make_cluster(
                        "Order", events={"app.OrderPlaced": _event(True)}
                    )
                }
            ),
        )
        right = _write_ir(
            tmp_path,
            "right.json",
            _minimal_ir(
                clusters={
                    "app.Order": _make_cluster(
                        "Order", events={"app.OrderPlaced": _event(False)}
                    )
                }
            ),
        )
        result = runner.invoke(
            app, ["ir", "diff", "-l", left, "-r", right], env={"COLUMNS": "200"}
        )
        assert "Avro compatibility" in result.output
        assert "FULL" in result.output
        assert "payload-compatible" in result.output
        assert "breaks FORWARD" not in result.output
        assert "breaks BACKWARD" not in result.output


def _em_command(name, fields=None):
    return {
        "element_type": "COMMAND",
        "fqn": f"app.{name}",
        "module": "app",
        "name": name,
        "fields": fields or {},
    }


def _em_command_handler(name):
    return {
        "element_type": "COMMAND_HANDLER",
        "fqn": f"app.{name}",
        "module": "app",
        "name": name,
        "handlers": {},
    }


def _em_type(name, version=1):
    """Return the `__type__` of event *name*.

    Consumers match events by `__type__`. A handler map keyed on the FQN or any
    other value matches no event, and no slice draws its consumer.
    """
    return f"Test.{name}.v{version}"


def _em_event(name, fields=None, is_fact_event=False, version=1):
    return {
        "element_type": "EVENT",
        "fqn": f"app.{name}",
        "module": "app",
        "name": name,
        "__type__": _em_type(name, version),
        "fields": fields or {},
        "is_fact_event": is_fact_event,
    }


def _em_event_handler(name, handlers=None):
    """Build an event handler, an automation the event model draws."""
    return {
        "element_type": "EVENT_HANDLER",
        "fqn": f"app.{name}",
        "module": "app",
        "name": name,
        "handlers": handlers or {},
    }


def _em_projector(name, projection_name, handlers=None):
    """Build a projector, the consumer node of a read model in the diagram."""
    return {
        "element_type": "PROJECTOR",
        "fqn": f"app.{name}",
        "module": "app",
        "name": name,
        "projector_for": f"app.{projection_name}",
        "handlers": handlers or {},
    }


def _em_process_manager(name, handlers=None):
    """Build a process manager, a cross-cluster automation under ``flows``."""
    return {
        "element_type": "PROCESS_MANAGER",
        "fqn": f"app.{name}",
        "module": "app",
        "name": name,
        "handlers": handlers or {},
    }


def _em_projection_group(name, fields=None, projectors=None):
    return {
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


def _added_lines(output):
    return [ln for ln in output.splitlines() if ln.strip().startswith("+")]


def _removed_lines(output):
    return [ln for ln in output.splitlines() if ln.strip().startswith("-")]


def _changed_lines(output):
    return [ln for ln in output.splitlines() if ln.strip().startswith("~")]


@pytest.mark.no_test_domain
class TestDiffEventModelFormat:
    def test_added_command_is_one_named_added_slice(self, tmp_path):
        # The event model never draws a command handler, so a new command and
        # its handler give one added slice.
        left = _write_ir(
            tmp_path,
            "left.json",
            _minimal_ir(clusters={"app.Order": _make_cluster("Order")}),
        )
        right = _write_ir(
            tmp_path,
            "right.json",
            _minimal_ir(
                clusters={
                    "app.Order": _make_cluster(
                        "Order",
                        commands={"app.ShipOrder": _em_command("ShipOrder")},
                        command_handlers={
                            "app.ShipHandler": _em_command_handler("ShipHandler")
                        },
                    )
                }
            ),
        )
        result = runner.invoke(
            app,
            ["ir", "diff", "-l", left, "-r", right, "--format=event-model"],
            env={"COLUMNS": "200"},
        )
        assert result.exit_code != 0
        assert _added_lines(result.output) == ["  + slice ShipOrder"]
        assert "ShipHandler" not in result.output

    def test_new_cluster_expands_to_one_slice_per_command(self, tmp_path):
        # The diff reports a whole new cluster as one entry, so the renderer
        # reads the right snapshot to name every command.
        left = _write_ir(tmp_path, "left.json", _minimal_ir())
        right = _write_ir(
            tmp_path,
            "right.json",
            _minimal_ir(
                clusters={
                    "app.Order": _make_cluster(
                        "Order",
                        commands={
                            "app.PlaceOrder": _em_command("PlaceOrder"),
                            "app.ShipOrder": _em_command("ShipOrder"),
                        },
                    )
                }
            ),
        )
        result = runner.invoke(
            app,
            ["ir", "diff", "-l", left, "-r", right, "--format=event-model"],
            env={"COLUMNS": "200"},
        )
        added = _added_lines(result.output)
        assert len(added) == 2, added
        assert any("PlaceOrder" in ln for ln in added)
        assert any("ShipOrder" in ln for ln in added)
        assert all("new cluster Order" in ln for ln in added)

    def test_command_less_new_cluster_names_the_aggregate(self, tmp_path):
        # A new cluster with no command has no trigger to name, so the
        # renderer names the aggregate.
        left = _write_ir(tmp_path, "left.json", _minimal_ir())
        right = _write_ir(
            tmp_path,
            "right.json",
            _minimal_ir(clusters={"app.Order": _make_cluster("Order")}),
        )
        result = runner.invoke(
            app,
            ["ir", "diff", "-l", left, "-r", right, "--format=event-model"],
            env={"COLUMNS": "200"},
        )
        assert _added_lines(result.output) == ["  + slice Order (new cluster)"]

    def test_removed_cluster_expands_to_one_slice_per_command(self, tmp_path):
        # The diff reports a whole removed cluster as one entry, so the
        # renderer reads the left snapshot to name every command. One aggregate
        # line for a multi-command cluster would leave out its commands.
        left = _write_ir(
            tmp_path,
            "left.json",
            _minimal_ir(
                clusters={
                    "app.Order": _make_cluster(
                        "Order",
                        commands={
                            "app.PlaceOrder": _em_command("PlaceOrder"),
                            "app.ShipOrder": _em_command("ShipOrder"),
                        },
                    )
                }
            ),
        )
        right = _write_ir(tmp_path, "right.json", _minimal_ir())
        result = runner.invoke(
            app,
            ["ir", "diff", "-l", left, "-r", right, "--format=event-model"],
            env={"COLUMNS": "200"},
        )
        removed = _removed_lines(result.output)
        assert len(removed) == 2, removed
        assert any("PlaceOrder" in ln for ln in removed)
        assert any("ShipOrder" in ln for ln in removed)
        assert all("removed cluster Order" in ln for ln in removed)

    def test_command_less_removed_cluster_names_the_aggregate(self, tmp_path):
        # A removed cluster with no command has no trigger to name, so the
        # renderer names the aggregate.
        left = _write_ir(
            tmp_path,
            "left.json",
            _minimal_ir(clusters={"app.Order": _make_cluster("Order")}),
        )
        right = _write_ir(tmp_path, "right.json", _minimal_ir())
        result = runner.invoke(
            app,
            ["ir", "diff", "-l", left, "-r", right, "--format=event-model"],
            env={"COLUMNS": "200"},
        )
        assert _removed_lines(result.output) == ["  - slice Order (removed cluster)"]

    def test_removed_projection_is_removed_read_model(self, tmp_path):
        left = _write_ir(
            tmp_path,
            "left.json",
            _minimal_ir(
                projections={"app.OrderSummary": _em_projection_group("OrderSummary")}
            ),
        )
        right = _write_ir(tmp_path, "right.json", _minimal_ir())
        result = runner.invoke(
            app,
            ["ir", "diff", "-l", left, "-r", right, "--format=event-model"],
            env={"COLUMNS": "200"},
        )
        assert _removed_lines(result.output) == ["  - read model OrderSummary"]

    def test_projection_gains_field_is_changed_read_model(self, tmp_path):
        left = _write_ir(
            tmp_path,
            "left.json",
            _minimal_ir(
                projections={"app.OrderSummary": _em_projection_group("OrderSummary")}
            ),
        )
        right = _write_ir(
            tmp_path,
            "right.json",
            _minimal_ir(
                projections={
                    "app.OrderSummary": _em_projection_group(
                        "OrderSummary",
                        fields={"total": {"kind": "standard", "type": "Integer"}},
                    )
                }
            ),
        )
        result = runner.invoke(
            app,
            ["ir", "diff", "-l", left, "-r", right, "--format=event-model"],
            env={"COLUMNS": "200"},
        )
        assert "Changed:" in result.output
        assert "read model OrderSummary: field total added" in result.output

    def test_identical_snapshots_report_no_model_changes(self, tmp_path):
        ir = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order", commands={"app.PlaceOrder": _em_command("PlaceOrder")}
                )
            }
        )
        left = _write_ir(tmp_path, "left.json", ir)
        right = _write_ir(tmp_path, "right.json", ir)
        result = runner.invoke(
            app,
            ["ir", "diff", "-l", left, "-r", right, "--format=event-model"],
            env={"COLUMNS": "200"},
        )
        assert result.exit_code == 0
        assert "No model changes." in result.output

    def test_non_slice_change_does_not_fabricate_a_slice(self, tmp_path):
        # The diff exits non-zero on a change to a domain metadata attribute.
        # That change is no model change, so the event-model output draws no
        # slice.
        left = _write_ir(tmp_path, "left.json", _minimal_ir())
        right_ir = _minimal_ir()
        right_ir["domain"]["command_processing"] = "async"
        right = _write_ir(tmp_path, "right.json", right_ir)
        result = runner.invoke(
            app,
            ["ir", "diff", "-l", left, "-r", right, "--format=event-model"],
            env={"COLUMNS": "200"},
        )
        assert result.exit_code != 0
        assert "No model changes." in result.output
        assert "slice" not in result.output

    def test_exit_code_parity_with_text_across_change_classes(self, tmp_path):
        added_cmd_right = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order", commands={"app.ShipOrder": _em_command("ShipOrder")}
                )
            }
        )
        cases = {
            "added_command": (
                _minimal_ir(clusters={"app.Order": _make_cluster("Order")}),
                added_cmd_right,
            ),
            "removed_projection": (
                _minimal_ir(
                    projections={
                        "app.OrderSummary": _em_projection_group("OrderSummary")
                    }
                ),
                _minimal_ir(),
            ),
            "changed_field": (
                _minimal_ir(
                    projections={
                        "app.OrderSummary": _em_projection_group("OrderSummary")
                    }
                ),
                _minimal_ir(
                    projections={
                        "app.OrderSummary": _em_projection_group(
                            "OrderSummary",
                            fields={"total": {"kind": "standard", "type": "Integer"}},
                        )
                    }
                ),
            ),
        }
        assert cases, "Expected parity cases but got none"
        for label, (left_ir, right_ir) in cases.items():
            left = _write_ir(tmp_path, f"{label}_left.json", left_ir)
            right = _write_ir(tmp_path, f"{label}_right.json", right_ir)
            text = runner.invoke(
                app, ["ir", "diff", "-l", left, "-r", right, "-f", "text"]
            )
            event_model = runner.invoke(
                app, ["ir", "diff", "-l", left, "-r", right, "--format=event-model"]
            )
            assert text.exit_code == event_model.exit_code, (
                f"{label}: text={text.exit_code} event-model={event_model.exit_code}"
            )
            # Every case here is a model change. The header proves that the
            # event-model renderer ran. An exit-code check alone would pass if
            # the branch fell through to the text renderer.
            assert "Model changes:" in event_model.output, label

    def test_exit_code_parity_under_warn_strictness(self, tmp_path):
        # Warn strictness exits 0 on a breaking change such as a removed
        # cluster.
        protean_dir = tmp_path / ".protean"
        protean_dir.mkdir()
        (protean_dir / "config.toml").write_text(
            '[compatibility]\nstrictness = "warn"\n', encoding="utf-8"
        )
        left = _write_ir(
            tmp_path,
            "left.json",
            _minimal_ir(clusters={"app.Order": _make_cluster("Order")}),
        )
        right = _write_ir(tmp_path, "right.json", _minimal_ir())
        text = runner.invoke(
            app,
            [
                "ir",
                "diff",
                "-l",
                left,
                "-r",
                right,
                "--dir",
                str(protean_dir),
                "-f",
                "text",
            ],
        )
        event_model = runner.invoke(
            app,
            [
                "ir",
                "diff",
                "-l",
                left,
                "-r",
                right,
                "--dir",
                str(protean_dir),
                "--format=event-model",
            ],
        )
        assert text.exit_code == 0
        assert event_model.exit_code == 0
        # The removed cluster is a removed slice, so the renderer ran and
        # printed it even though the exit code is 0 under warn strictness. This
        # cluster has no command, so it is named by its aggregate.
        assert "Model changes:" in event_model.output
        assert _removed_lines(event_model.output) == [
            "  - slice Order (removed cluster)"
        ]


@pytest.mark.no_test_domain
class TestDiffEventModelClusterChanges:
    def _run(self, tmp_path, left_ir, right_ir):
        left = _write_ir(tmp_path, "left.json", left_ir)
        right = _write_ir(tmp_path, "right.json", right_ir)
        return runner.invoke(
            app,
            ["ir", "diff", "-l", left, "-r", right, "--format=event-model"],
            env={"COLUMNS": "200"},
        )

    def test_changed_cluster_reports_each_intrinsic_participant(self, tmp_path):
        left_ir = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    fields={"status": {"kind": "standard", "type": "String"}},
                    events={"app.OrderPlaced": _em_event("OrderPlaced")},
                    commands={
                        "app.PlaceOrder": _em_command(
                            "PlaceOrder",
                            fields={"qty": {"kind": "standard", "type": "Integer"}},
                        )
                    },
                )
            }
        )
        right_ir = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    fields={
                        "status": {"kind": "standard", "type": "String"},
                        "total": {"kind": "standard", "type": "Integer"},
                    },
                    events={
                        "app.OrderPlaced": _em_event(
                            "OrderPlaced",
                            fields={"at": {"kind": "standard", "type": "DateTime"}},
                        ),
                        "app.OrderShipped": _em_event("OrderShipped"),
                    },
                    commands={
                        "app.PlaceOrder": _em_command(
                            "PlaceOrder",
                            fields={
                                "qty": {"kind": "standard", "type": "Integer"},
                                "note": {"kind": "standard", "type": "String"},
                            },
                        )
                    },
                )
            }
        )
        result = self._run(tmp_path, left_ir, right_ir)
        changed = "\n".join(_changed_lines(result.output))
        assert "slice Order: aggregate field total added" in changed
        assert "slice Order: event OrderPlaced field at added" in changed
        assert "slice Order: event OrderShipped added" in changed
        assert "slice Order: command PlaceOrder field note added" in changed

    def test_fact_events_are_filtered_non_fact_events_are_reported(self, tmp_path):
        # The diagram never draws a fact event, so the renderer drops an added
        # or changed one. The Order cluster keeps PlaceOrder on both sides, so
        # the diff reports a changed cluster.
        left_ir = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    commands={"app.PlaceOrder": _em_command("PlaceOrder")},
                    events={
                        "app.FactOrder": _em_event(
                            "FactOrder",
                            fields={"a": {"kind": "standard", "type": "String"}},
                            is_fact_event=True,
                        )
                    },
                )
            }
        )
        right_ir = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    commands={"app.PlaceOrder": _em_command("PlaceOrder")},
                    events={
                        "app.FactOrder": _em_event(
                            "FactOrder",
                            fields={
                                "a": {"kind": "standard", "type": "String"},
                                "b": {"kind": "standard", "type": "String"},
                            },
                            is_fact_event=True,
                        ),
                        "app.FactShipped": _em_event("FactShipped", is_fact_event=True),
                        "app.OrderShipped": _em_event("OrderShipped"),
                    },
                )
            }
        )
        result = self._run(tmp_path, left_ir, right_ir)
        assert "event OrderShipped added" in result.output
        assert "FactShipped" not in result.output
        assert "FactOrder" not in result.output

    def test_a_removed_fact_event_is_not_reported(self, tmp_path):
        # Only the left snapshot holds a removed event's fact flag. The diagram
        # never drew the fact event, so losing it is no model change.
        left_ir = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    commands={"app.PlaceOrder": _em_command("PlaceOrder")},
                    events={
                        "app.FactOrder": _em_event("FactOrder", is_fact_event=True),
                        "app.OrderShipped": _em_event("OrderShipped"),
                    },
                )
            }
        )
        right_ir = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    commands={"app.PlaceOrder": _em_command("PlaceOrder")},
                    events={},
                )
            }
        )
        result = self._run(tmp_path, left_ir, right_ir)
        changed = "\n".join(_changed_lines(result.output))
        assert "slice Order: event OrderShipped removed" in changed
        assert "FactOrder" not in result.output

    def test_a_fact_event_turning_into_an_event_joins_the_model(self, tmp_path):
        left_ir = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    commands={"app.PlaceOrder": _em_command("PlaceOrder")},
                    events={
                        "app.OrderPlaced": _em_event("OrderPlaced", is_fact_event=True)
                    },
                )
            }
        )
        right_ir = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    commands={"app.PlaceOrder": _em_command("PlaceOrder")},
                    events={"app.OrderPlaced": _em_event("OrderPlaced")},
                )
            }
        )
        result = self._run(tmp_path, left_ir, right_ir)
        changed = "\n".join(_changed_lines(result.output))
        assert (
            "slice Order: event OrderPlaced added (no longer a fact event)" in changed
        )

    def test_an_event_type_change_is_a_changed_event(self, tmp_path):
        # Every consumer routes on `__type__`, so a version bump changes the
        # slice edges with no field moved. The renderer reports the event as a
        # bare "changed" line.
        left_ir = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    commands={"app.PlaceOrder": _em_command("PlaceOrder")},
                    events={"app.OrderPlaced": _em_event("OrderPlaced")},
                )
            }
        )
        right_ir = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    commands={"app.PlaceOrder": _em_command("PlaceOrder")},
                    events={"app.OrderPlaced": _em_event("OrderPlaced", version=2)},
                )
            }
        )
        result = self._run(tmp_path, left_ir, right_ir)
        assert "slice Order: event OrderPlaced changed" in "\n".join(
            _changed_lines(result.output)
        )

    def test_an_aggregate_invariant_or_option_change_is_a_changed_slice(self, tmp_path):
        # The slice draws the aggregate, so a change to it is a model change
        # even when no field moved.
        left_cluster = _make_cluster(
            "Order", commands={"app.PlaceOrder": _em_command("PlaceOrder")}
        )
        right_cluster = copy.deepcopy(left_cluster)
        right_cluster["aggregate"]["invariants"]["post"] = [
            {"name": "total_is_positive"}
        ]
        right_cluster["aggregate"]["options"]["limit"] = 50
        result = self._run(
            tmp_path,
            _minimal_ir(clusters={"app.Order": left_cluster}),
            _minimal_ir(clusters={"app.Order": right_cluster}),
        )
        assert "slice Order: aggregate changed" in "\n".join(
            _changed_lines(result.output)
        )

    def test_a_command_option_change_is_a_changed_slice(self, tmp_path):
        # The slice draws the command that triggers it, so a command change
        # with no field moved is a model change.
        left_command = _em_command("PlaceOrder")
        right_command = dict(left_command, options={"part_of": "app.Order"})
        result = self._run(
            tmp_path,
            _minimal_ir(
                clusters={
                    "app.Order": _make_cluster(
                        "Order", commands={"app.PlaceOrder": left_command}
                    )
                }
            ),
            _minimal_ir(
                clusters={
                    "app.Order": _make_cluster(
                        "Order", commands={"app.PlaceOrder": right_command}
                    )
                }
            ),
        )
        assert "slice Order: command PlaceOrder changed" in "\n".join(
            _changed_lines(result.output)
        )

    def test_a_method_edges_only_change_is_not_a_model_change(self, tmp_path):
        # `method_edges` holds the fail-open raise and invoke derivation. The
        # event model generators never read it, so a change confined to it
        # draws nothing new.
        left_cluster = _make_cluster(
            "Order", commands={"app.PlaceOrder": _em_command("PlaceOrder")}
        )
        left_cluster["aggregate"]["method_edges"] = {"place": {"raises": []}}
        right_cluster = copy.deepcopy(left_cluster)
        right_cluster["aggregate"]["method_edges"] = {
            "place": {"raises": ["app.OrderPlaced"]}
        }
        result = self._run(
            tmp_path,
            _minimal_ir(clusters={"app.Order": left_cluster}),
            _minimal_ir(clusters={"app.Order": right_cluster}),
        )
        assert result.output.strip() == "No model changes."


@pytest.mark.no_test_domain
class TestDiffEventModelAutomationRouting:
    def _run(self, tmp_path, left_ir, right_ir):
        left = _write_ir(tmp_path, "left.json", left_ir)
        right = _write_ir(tmp_path, "right.json", right_ir)
        return runner.invoke(
            app,
            ["ir", "diff", "-l", left, "-r", right, "--format=event-model"],
            env={"COLUMNS": "200"},
        )

    def _order_cluster(self, event_handlers=None):
        return _make_cluster(
            "Order",
            commands={"app.PlaceOrder": _em_command("PlaceOrder")},
            events={"app.OrderPlaced": _em_event("OrderPlaced")},
            event_handlers=event_handlers or {},
        )

    def test_event_handler_add_and_remove_route_to_added_and_removed(self, tmp_path):
        # The renderer lists a new event handler under Added and a lost one
        # under Removed. A "~ ... added" line under Changed would contradict
        # itself.
        handlers = {_em_type("OrderPlaced"): ["on_placed"]}
        left_ir = _minimal_ir(
            clusters={
                "app.Order": self._order_cluster(
                    event_handlers={
                        "app.OldHandler": _em_event_handler("OldHandler", handlers)
                    }
                )
            }
        )
        right_ir = _minimal_ir(
            clusters={
                "app.Order": self._order_cluster(
                    event_handlers={
                        "app.NewHandler": _em_event_handler("NewHandler", handlers)
                    }
                )
            }
        )
        result = self._run(tmp_path, left_ir, right_ir)
        assert "  + automation NewHandler" in _added_lines(result.output)
        assert "  - automation OldHandler" in _removed_lines(result.output)
        assert not any("Handler" in ln for ln in _changed_lines(result.output))

    def test_handler_matching_no_drawn_event_is_not_reported(self, tmp_path):
        # An event handler is a node in a slice only where its handler map
        # matches a non-fact event. One with an empty map, and one wired to a
        # fact event, are drawn nowhere, so gaining them is not a model change.
        left_ir = _minimal_ir(clusters={"app.Order": self._order_cluster()})
        right_ir = _minimal_ir(
            clusters={
                "app.Order": self._order_cluster(
                    event_handlers={
                        "app.Unwired": _em_event_handler("Unwired"),
                        "app.FactOnly": _em_event_handler(
                            "FactOnly", {_em_type("OrderArchived"): ["on_archived"]}
                        ),
                    }
                )
            }
        )
        result = self._run(tmp_path, left_ir, right_ir)
        assert result.output.strip() == "No model changes."

    def test_added_process_manager_routes_to_added(self, tmp_path):
        # A new process manager is a new automation, so the renderer lists it
        # under Added with a "+".
        cluster = {"app.Order": self._order_cluster()}
        left_ir = _minimal_ir(clusters=cluster)
        right_ir = _minimal_ir(
            clusters=cluster,
            flows={
                "domain_services": {},
                "process_managers": {
                    "app.FulfillmentPM": _em_process_manager(
                        "FulfillmentPM", {_em_type("OrderPlaced"): {"start": True}}
                    )
                },
                "subscribers": {},
            },
        )
        result = self._run(tmp_path, left_ir, right_ir)
        assert "  + automation FulfillmentPM" in _added_lines(result.output)
        assert not any("FulfillmentPM" in ln for ln in _changed_lines(result.output))

    def test_a_rewired_handler_is_a_changed_automation(self, tmp_path):
        # The node moves to a different event, which is a change the diagram
        # shows, so the handler belongs under Changed.
        cluster = self._order_cluster(
            event_handlers={
                "app.Notifier": _em_event_handler(
                    "Notifier", {_em_type("OrderPlaced"): ["on_placed"]}
                )
            }
        )
        left_ir = _minimal_ir(clusters={"app.Order": cluster})
        right_ir = copy.deepcopy(left_ir)
        right_ir["clusters"]["app.Order"]["event_handlers"]["app.Notifier"][
            "handlers"
        ] = {_em_type("OrderPlaced", version=2): ["on_placed"]}
        right_ir["clusters"]["app.Order"]["events"]["app.OrderPlaced"] = _em_event(
            "OrderPlaced", version=2
        )
        result = self._run(tmp_path, left_ir, right_ir)
        assert "  ~ automation Notifier" in _changed_lines(result.output)

    def test_a_method_edges_only_change_on_a_handler_is_not_a_model_change(
        self, tmp_path
    ):
        # An event handler carries `method_edges` too. The renderer routes a
        # handler by its `handlers` map and never reads that derivation, so a
        # delta confined to it moves no node and is not an automation change.
        cluster = self._order_cluster(
            event_handlers={
                "app.Notifier": _em_event_handler(
                    "Notifier", {_em_type("OrderPlaced"): ["on_placed"]}
                )
            }
        )
        left_ir = _minimal_ir(clusters={"app.Order": cluster})
        right_ir = copy.deepcopy(left_ir)
        right_ir["clusters"]["app.Order"]["event_handlers"]["app.Notifier"][
            "method_edges"
        ] = {"on_placed": {"invokes": ["app.Order.ship"]}}
        result = self._run(tmp_path, left_ir, right_ir)
        assert result.output.strip() == "No model changes."

    def test_a_renamed_handler_method_is_not_a_model_change(self, tmp_path):
        # The renderer routes a handler by the event `__type__` keys in its
        # `handlers` map and never reads the mapped method names. Renaming the
        # method while the same event still routes to the same handler moves no
        # node, so it is not an automation change.
        cluster = self._order_cluster(
            event_handlers={
                "app.Notifier": _em_event_handler(
                    "Notifier", {_em_type("OrderPlaced"): ["on_placed"]}
                )
            }
        )
        left_ir = _minimal_ir(clusters={"app.Order": cluster})
        right_ir = copy.deepcopy(left_ir)
        right_ir["clusters"]["app.Order"]["event_handlers"]["app.Notifier"][
            "handlers"
        ] = {_em_type("OrderPlaced"): ["handle_placed"]}
        result = self._run(tmp_path, left_ir, right_ir)
        assert result.output.strip() == "No model changes."

    def test_a_process_manager_lifecycle_flip_is_a_changed_automation(self, tmp_path):
        # A process manager's `start`/`end` lifecycle is drawn (in its node
        # label and on the edge into it), so flipping it under the same event is
        # a change the diagram shows.
        cluster = {"app.Order": self._order_cluster()}
        left_ir = _minimal_ir(
            clusters=cluster,
            flows={
                "domain_services": {},
                "process_managers": {
                    "app.FulfillmentPM": _em_process_manager(
                        "FulfillmentPM", {_em_type("OrderPlaced"): {"start": True}}
                    )
                },
                "subscribers": {},
            },
        )
        right_ir = copy.deepcopy(left_ir)
        right_ir["flows"]["process_managers"]["app.FulfillmentPM"]["handlers"] = {
            _em_type("OrderPlaced"): {"start": False, "end": True}
        }
        result = self._run(tmp_path, left_ir, right_ir)
        assert "  ~ automation FulfillmentPM" in _changed_lines(result.output)

    def test_a_process_manager_method_rename_is_not_a_model_change(self, tmp_path):
        # The same event, same lifecycle, only the mapped method names differ.
        # The renderer never reads those names, so the diagram is unchanged.
        cluster = {"app.Order": self._order_cluster()}
        left_ir = _minimal_ir(
            clusters=cluster,
            flows={
                "domain_services": {},
                "process_managers": {
                    "app.FulfillmentPM": _em_process_manager(
                        "FulfillmentPM",
                        {_em_type("OrderPlaced"): {"start": True, "methods": ["on_a"]}},
                    )
                },
                "subscribers": {},
            },
        )
        right_ir = copy.deepcopy(left_ir)
        right_ir["flows"]["process_managers"]["app.FulfillmentPM"]["handlers"] = {
            _em_type("OrderPlaced"): {"start": True, "methods": ["on_b"]}
        }
        result = self._run(tmp_path, left_ir, right_ir)
        assert result.output.strip() == "No model changes."

    def test_handlers_of_a_whole_new_cluster_are_added_automations(self, tmp_path):
        # A whole new cluster collapses to one diff entry, so its event
        # handlers are never in `clusters.changed`. They are drawn nodes all
        # the same, and are enumerated from the right snapshot.
        left_ir = _minimal_ir()
        right_ir = _minimal_ir(
            clusters={
                "app.Order": self._order_cluster(
                    event_handlers={
                        "app.Notifier": _em_event_handler(
                            "Notifier", {_em_type("OrderPlaced"): ["on_placed"]}
                        ),
                        "app.Unwired": _em_event_handler("Unwired"),
                    }
                )
            }
        )
        result = self._run(tmp_path, left_ir, right_ir)
        added = _added_lines(result.output)
        assert "  + automation Notifier" in added
        # The unwired handler is a node in no slice, so it stays out.
        assert not any("Unwired" in ln for ln in result.output.splitlines())

    def test_handlers_of_a_whole_removed_cluster_are_removed_automations(
        self, tmp_path
    ):
        # The mirror case, read from the left snapshot: the cluster and every
        # automation it defined are gone from the diagram.
        left_ir = _minimal_ir(
            clusters={
                "app.Order": self._order_cluster(
                    event_handlers={
                        "app.Notifier": _em_event_handler(
                            "Notifier", {_em_type("OrderPlaced"): ["on_placed"]}
                        )
                    }
                )
            }
        )
        right_ir = _minimal_ir()
        result = self._run(tmp_path, left_ir, right_ir)
        assert "  - automation Notifier" in _removed_lines(result.output)

    def test_process_manager_matching_no_drawn_event_is_not_reported(self, tmp_path):
        # Same predicate for a process manager: one that starts on an event no
        # cluster raises has no node in any slice.
        cluster = {"app.Order": self._order_cluster()}
        left_ir = _minimal_ir(clusters=cluster)
        right_ir = _minimal_ir(
            clusters=cluster,
            flows={
                "domain_services": {},
                "process_managers": {
                    "app.OrphanPM": _em_process_manager(
                        "OrphanPM", {_em_type("NothingRaisesThis"): {"start": True}}
                    )
                },
                "subscribers": {},
            },
        )
        result = self._run(tmp_path, left_ir, right_ir)
        assert result.output.strip() == "No model changes."


@pytest.mark.no_test_domain
class TestDiffEventModelProjectors:
    def test_projector_add_remove_and_rewire_are_reported(self, tmp_path):
        # The projection's own fields are identical on both sides, so the only
        # signal is the projectors. A projector is the read model's node in the
        # slice, so one that appears or disappears is a node the diagram gained
        # or lost, and one rewired to a different event is a changed node.
        clusters = {
            "app.Order": _make_cluster(
                "Order",
                commands={"app.PlaceOrder": _em_command("PlaceOrder")},
                events={
                    "app.OrderPlaced": _em_event("OrderPlaced"),
                    "app.OrderShipped": _em_event("OrderShipped"),
                },
            )
        }
        left_ir = _minimal_ir(
            clusters=clusters,
            projections={
                "app.OrderSummary": _em_projection_group(
                    "OrderSummary",
                    projectors={
                        "app.Proj1": _em_projector(
                            "Proj1",
                            "OrderSummary",
                            handlers={_em_type("OrderPlaced"): ["on_placed"]},
                        ),
                        "app.ProjGone": _em_projector(
                            "ProjGone",
                            "OrderSummary",
                            handlers={_em_type("OrderPlaced"): ["on_placed"]},
                        ),
                    },
                )
            },
        )
        right_ir = _minimal_ir(
            clusters=clusters,
            projections={
                "app.OrderSummary": _em_projection_group(
                    "OrderSummary",
                    projectors={
                        "app.Proj1": _em_projector(
                            "Proj1",
                            "OrderSummary",
                            handlers={_em_type("OrderShipped"): ["on_shipped"]},
                        ),
                        "app.ProjNew": _em_projector(
                            "ProjNew",
                            "OrderSummary",
                            handlers={_em_type("OrderShipped"): ["on_shipped"]},
                        ),
                    },
                )
            },
        )
        left = _write_ir(tmp_path, "left.json", left_ir)
        right = _write_ir(tmp_path, "right.json", right_ir)
        result = runner.invoke(
            app,
            ["ir", "diff", "-l", left, "-r", right, "--format=event-model"],
            env={"COLUMNS": "200"},
        )
        assert "No model changes." not in result.output
        changed = "\n".join(_changed_lines(result.output))
        assert "read model OrderSummary: projector Proj1 changed" in changed
        assert "  + read model OrderSummary: projector ProjNew" in _added_lines(
            result.output
        )
        assert "  - read model OrderSummary: projector ProjGone" in _removed_lines(
            result.output
        )

    def test_a_projector_matching_no_drawn_event_is_not_reported(self, tmp_path):
        # A projector is drawn only where it matches a non-fact event, the same
        # rule as any other consumer. One wired to a fact event, and one wired
        # to nothing, are nodes in no slice.
        clusters = {
            "app.Order": _make_cluster(
                "Order",
                commands={"app.PlaceOrder": _em_command("PlaceOrder")},
                events={
                    "app.OrderPlaced": _em_event("OrderPlaced"),
                    "app.FactOrder": _em_event("FactOrder", is_fact_event=True),
                },
            )
        }
        left_ir = _minimal_ir(
            clusters=clusters,
            projections={
                "app.OrderSummary": _em_projection_group(
                    "OrderSummary",
                    projectors={
                        "app.Proj1": _em_projector(
                            "Proj1",
                            "OrderSummary",
                            handlers={_em_type("OrderPlaced"): ["on_placed"]},
                        )
                    },
                )
            },
        )
        right_ir = copy.deepcopy(left_ir)
        right_ir["projections"]["app.OrderSummary"]["projectors"].update(
            {
                "app.ProjFactOnly": _em_projector(
                    "ProjFactOnly",
                    "OrderSummary",
                    handlers={_em_type("FactOrder"): ["on_fact"]},
                ),
                "app.ProjUnwired": _em_projector("ProjUnwired", "OrderSummary"),
            }
        )
        left = _write_ir(tmp_path, "left.json", left_ir)
        right = _write_ir(tmp_path, "right.json", right_ir)
        result = runner.invoke(
            app,
            ["ir", "diff", "-l", left, "-r", right, "--format=event-model"],
            env={"COLUMNS": "200"},
        )
        assert result.output.strip() == "No model changes."

    def test_a_projector_method_edges_only_change_is_not_a_read_model_change(
        self, tmp_path
    ):
        # A projector carries `method_edges` like any other element. The
        # renderer draws a projector from its `handlers` map alone, so a delta
        # confined to that derivation is not a change to the read model.
        left_ir = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    commands={"app.PlaceOrder": _em_command("PlaceOrder")},
                    events={"app.OrderPlaced": _em_event("OrderPlaced")},
                )
            },
            projections={
                "app.OrderSummary": _em_projection_group(
                    "OrderSummary",
                    projectors={
                        "app.Proj1": _em_projector(
                            "Proj1",
                            "OrderSummary",
                            handlers={_em_type("OrderPlaced"): ["on_placed"]},
                        )
                    },
                )
            },
        )
        right_ir = copy.deepcopy(left_ir)
        right_ir["projections"]["app.OrderSummary"]["projectors"]["app.Proj1"][
            "method_edges"
        ] = {"on_placed": {"invokes": ["app.Order.ship"]}}
        left = _write_ir(tmp_path, "left.json", left_ir)
        right = _write_ir(tmp_path, "right.json", right_ir)
        result = runner.invoke(
            app,
            ["ir", "diff", "-l", left, "-r", right, "--format=event-model"],
            env={"COLUMNS": "200"},
        )
        assert result.output.strip() == "No model changes."

    def test_a_projector_method_rename_is_not_a_read_model_change(self, tmp_path):
        # The renderer draws a projector from the event `__type__` keys in its
        # `handlers` map and never reads the mapped method names. Renaming the
        # method under the same event leaves the read model's node unchanged.
        left_ir = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    commands={"app.PlaceOrder": _em_command("PlaceOrder")},
                    events={"app.OrderPlaced": _em_event("OrderPlaced")},
                )
            },
            projections={
                "app.OrderSummary": _em_projection_group(
                    "OrderSummary",
                    projectors={
                        "app.Proj1": _em_projector(
                            "Proj1",
                            "OrderSummary",
                            handlers={_em_type("OrderPlaced"): ["on_placed"]},
                        )
                    },
                )
            },
        )
        right_ir = copy.deepcopy(left_ir)
        right_ir["projections"]["app.OrderSummary"]["projectors"]["app.Proj1"][
            "handlers"
        ] = {_em_type("OrderPlaced"): ["handle_placed"]}
        left = _write_ir(tmp_path, "left.json", left_ir)
        right = _write_ir(tmp_path, "right.json", right_ir)
        result = runner.invoke(
            app,
            ["ir", "diff", "-l", left, "-r", right, "--format=event-model"],
            env={"COLUMNS": "200"},
        )
        assert result.output.strip() == "No model changes."

    def test_a_read_model_option_change_is_a_changed_read_model(self, tmp_path):
        # The read model is a participant the slice draws, so a change to it
        # counts even when no field moved.
        left_ir = _minimal_ir(
            projections={"app.OrderSummary": _em_projection_group("OrderSummary")}
        )
        right_ir = copy.deepcopy(left_ir)
        right_ir["projections"]["app.OrderSummary"]["projection"]["options"] = {
            "provider": "memory"
        }
        left = _write_ir(tmp_path, "left.json", left_ir)
        right = _write_ir(tmp_path, "right.json", right_ir)
        result = runner.invoke(
            app,
            ["ir", "diff", "-l", left, "-r", right, "--format=event-model"],
            env={"COLUMNS": "200"},
        )
        assert "read model OrderSummary: changed" in "\n".join(
            _changed_lines(result.output)
        )


@pytest.mark.no_test_domain
class TestDiffEventModelConsumerTopology:
    def _run(self, tmp_path, left_ir, right_ir):
        left = _write_ir(tmp_path, "left.json", left_ir)
        right = _write_ir(tmp_path, "right.json", right_ir)
        return runner.invoke(
            app,
            ["ir", "diff", "-l", left, "-r", right, "--format=event-model"],
            env={"COLUMNS": "200"},
        )

    def _wired_ir(self, events=None):
        handlers = {_em_type("OrderPlaced"): ["on_placed"]}
        return _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    commands={"app.PlaceOrder": _em_command("PlaceOrder")},
                    events=events
                    if events is not None
                    else {"app.OrderPlaced": _em_event("OrderPlaced")},
                    event_handlers={
                        "app.Notifier": _em_event_handler("Notifier", handlers)
                    },
                )
            },
            projections={
                "app.OrderSummary": _em_projection_group(
                    "OrderSummary",
                    projectors={
                        "app.Proj1": _em_projector(
                            "Proj1", "OrderSummary", handlers=handlers
                        )
                    },
                )
            },
        )

    def test_an_event_becoming_a_fact_event_removes_its_consumers(self, tmp_path):
        # The consumers themselves are identical on both sides. The event they
        # match turns into a fact event, which the diagram does not draw, so
        # both consumer nodes disappear from the slice.
        left_ir = self._wired_ir()
        right_ir = self._wired_ir(
            events={"app.OrderPlaced": _em_event("OrderPlaced", is_fact_event=True)}
        )
        result = self._run(tmp_path, left_ir, right_ir)
        removed = _removed_lines(result.output)
        assert "  - automation Notifier" in removed
        assert "  - read model OrderSummary: projector Proj1" in removed
        assert not any("Notifier" in ln for ln in _changed_lines(result.output))
        assert not any("Proj1" in ln for ln in _changed_lines(result.output))

    def test_an_event_leaving_fact_status_adds_its_consumers(self, tmp_path):
        # The mirror case: the event becomes drawable, so the consumers that
        # already matched it gain their nodes.
        left_ir = self._wired_ir(
            events={"app.OrderPlaced": _em_event("OrderPlaced", is_fact_event=True)}
        )
        right_ir = self._wired_ir()
        result = self._run(tmp_path, left_ir, right_ir)
        added = _added_lines(result.output)
        assert "  + automation Notifier" in added
        assert "  + read model OrderSummary: projector Proj1" in added

    def test_removing_the_only_matched_event_removes_its_consumers(self, tmp_path):
        # The handler and the projector are unchanged. The event they both
        # match is removed, so the diagram drops their nodes.
        left_ir = self._wired_ir()
        right_ir = self._wired_ir(events={})
        result = self._run(tmp_path, left_ir, right_ir)
        removed = _removed_lines(result.output)
        assert "  - automation Notifier" in removed
        assert "  - read model OrderSummary: projector Proj1" in removed

    def test_an_empty_handler_map_gaining_a_live_route_is_an_added_automation(
        self, tmp_path
    ):
        # The handler is drawn nowhere on the left, so its first live route is a
        # node the diagram gained, not a changed node.
        left_ir = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    commands={"app.PlaceOrder": _em_command("PlaceOrder")},
                    event_handlers={"app.Notifier": _em_event_handler("Notifier")},
                )
            }
        )
        right_ir = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    commands={"app.PlaceOrder": _em_command("PlaceOrder")},
                    events={"app.OrderPlaced": _em_event("OrderPlaced")},
                    event_handlers={
                        "app.Notifier": _em_event_handler(
                            "Notifier", {_em_type("OrderPlaced"): ["on_placed"]}
                        )
                    },
                )
            }
        )
        result = self._run(tmp_path, left_ir, right_ir)
        assert "  + automation Notifier" in _added_lines(result.output)
        assert not any("Notifier" in ln for ln in _changed_lines(result.output))

    def test_a_route_to_an_undrawn_event_is_not_a_model_change(self, tmp_path):
        # Both consumers keep their live route to OrderPlaced and gain a second
        # one: to a fact event, and to a type no cluster raises. Neither is
        # drawn, so no edge and no node moved.
        left_ir = self._wired_ir(
            events={
                "app.OrderPlaced": _em_event("OrderPlaced"),
                "app.OrderArchived": _em_event("OrderArchived", is_fact_event=True),
            }
        )
        right_ir = copy.deepcopy(left_ir)
        extra = {
            _em_type("OrderPlaced"): ["on_placed"],
            _em_type("OrderArchived"): ["on_archived"],
            _em_type("NothingRaisesThis"): ["on_nothing"],
        }
        right_ir["clusters"]["app.Order"]["event_handlers"]["app.Notifier"][
            "handlers"
        ] = extra
        right_ir["projections"]["app.OrderSummary"]["projectors"]["app.Proj1"][
            "handlers"
        ] = extra
        result = self._run(tmp_path, left_ir, right_ir)
        assert result.output.strip() == "No model changes."

    def test_dropping_a_route_to_an_undrawn_event_is_not_a_model_change(self, tmp_path):
        # The mirror case: the route that goes away named a fact event, so the
        # left-hand diagram never drew it either.
        right_ir = self._wired_ir(
            events={
                "app.OrderPlaced": _em_event("OrderPlaced"),
                "app.OrderArchived": _em_event("OrderArchived", is_fact_event=True),
            }
        )
        left_ir = copy.deepcopy(right_ir)
        left_ir["clusters"]["app.Order"]["event_handlers"]["app.Notifier"][
            "handlers"
        ] = {
            _em_type("OrderPlaced"): ["on_placed"],
            _em_type("OrderArchived"): ["on_archived"],
        }
        result = self._run(tmp_path, left_ir, right_ir)
        assert result.output.strip() == "No model changes."

    def test_dropping_a_drawn_route_is_a_changed_automation(self, tmp_path):
        # The handler keeps a live route to OrderPlaced, so its node stays, but
        # it loses the edge from OrderShipped. That edge was drawn, so the
        # handler is a changed consumer.
        left_ir = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    commands={"app.PlaceOrder": _em_command("PlaceOrder")},
                    events={
                        "app.OrderPlaced": _em_event("OrderPlaced"),
                        "app.OrderShipped": _em_event("OrderShipped"),
                    },
                    event_handlers={
                        "app.Notifier": _em_event_handler(
                            "Notifier",
                            {
                                _em_type("OrderPlaced"): ["on_placed"],
                                _em_type("OrderShipped"): ["on_shipped"],
                            },
                        )
                    },
                )
            }
        )
        right_ir = copy.deepcopy(left_ir)
        right_ir["clusters"]["app.Order"]["event_handlers"]["app.Notifier"][
            "handlers"
        ] = {_em_type("OrderPlaced"): ["on_placed"]}
        result = self._run(tmp_path, left_ir, right_ir)
        assert "  ~ automation Notifier" in _changed_lines(result.output)

    def test_a_whole_new_projection_is_reported_once(self, tmp_path):
        # The "read model OrderSummary" line already says the read model is
        # new, so its projector does not repeat it.
        left_ir = _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    commands={"app.PlaceOrder": _em_command("PlaceOrder")},
                    events={"app.OrderPlaced": _em_event("OrderPlaced")},
                )
            }
        )
        right_ir = copy.deepcopy(left_ir)
        right_ir["projections"] = {
            "app.OrderSummary": _em_projection_group(
                "OrderSummary",
                projectors={
                    "app.Proj1": _em_projector(
                        "Proj1",
                        "OrderSummary",
                        handlers={_em_type("OrderPlaced"): ["on_placed"]},
                    )
                },
            )
        }
        result = self._run(tmp_path, left_ir, right_ir)
        assert _added_lines(result.output) == ["  + read model OrderSummary"]

    def test_a_handler_moved_to_another_cluster_is_a_changed_automation(self, tmp_path):
        # The handler keeps its FQN and the diagram draws it on both sides. On
        # the right it matches an event of the Shipment aggregate. The diff
        # reports a removed handler under Order and an added one under
        # Shipment, and no changed handler. Only the slices of the two
        # snapshots show that the node moved.
        def _ir(order_handlers, shipment_handlers):
            return _minimal_ir(
                clusters={
                    "app.Order": _make_cluster(
                        "Order",
                        commands={"app.PlaceOrder": _em_command("PlaceOrder")},
                        events={"app.OrderPlaced": _em_event("OrderPlaced")},
                        event_handlers=order_handlers,
                    ),
                    "app.Shipment": _make_cluster(
                        "Shipment",
                        commands={"app.ShipOrder": _em_command("ShipOrder")},
                        events={"app.OrderShipped": _em_event("OrderShipped")},
                        event_handlers=shipment_handlers,
                    ),
                }
            )

        notifier_on_order = {
            "app.Notifier": _em_event_handler(
                "Notifier", {_em_type("OrderPlaced"): ["on_placed"]}
            )
        }
        notifier_on_shipment = {
            "app.Notifier": _em_event_handler(
                "Notifier", {_em_type("OrderShipped"): ["on_shipped"]}
            )
        }
        result = self._run(
            tmp_path,
            _ir(notifier_on_order, {}),
            _ir({}, notifier_on_shipment),
        )
        assert "  ~ automation Notifier" in _changed_lines(result.output)

    def test_a_consumer_losing_one_of_its_two_slices_is_reported(self, tmp_path):
        # Both consumers are wired to an event in each of two clusters, so each
        # is drawn twice. Order's event goes away, which costs them their node
        # in that slice while their node in the Shipment slice stays. Nothing in
        # either consumer's own delta moved, so only the slices they are drawn
        # in say so.
        handlers = {
            _em_type("OrderPlaced"): ["on_placed"],
            _em_type("OrderShipped"): ["on_shipped"],
        }

        def _ir(order_events):
            return _minimal_ir(
                clusters={
                    "app.Order": _make_cluster(
                        "Order",
                        commands={"app.PlaceOrder": _em_command("PlaceOrder")},
                        events=order_events,
                        event_handlers={
                            "app.Notifier": _em_event_handler("Notifier", handlers)
                        },
                    ),
                    "app.Shipment": _make_cluster(
                        "Shipment",
                        commands={"app.ShipOrder": _em_command("ShipOrder")},
                        events={"app.OrderShipped": _em_event("OrderShipped")},
                    ),
                },
                projections={
                    "app.OrderSummary": _em_projection_group(
                        "OrderSummary",
                        projectors={
                            "app.Proj1": _em_projector(
                                "Proj1", "OrderSummary", handlers=handlers
                            )
                        },
                    )
                },
            )

        result = self._run(
            tmp_path,
            _ir({"app.OrderPlaced": _em_event("OrderPlaced")}),
            _ir({}),
        )
        changed = _changed_lines(result.output)
        assert "  ~ automation Notifier" in changed
        assert "  ~ read model OrderSummary: projector Proj1 changed" in changed

    def test_a_pm_lifecycle_flip_on_an_undrawn_route_is_a_changed_automation(
        self, tmp_path
    ):
        # A process manager's node label carries the lifecycle across all of its
        # routes, drawn or not. The flip here is on a route to an event no
        # cluster raises, so no edge moves, but the label the PM is drawn with
        # in the Order slice goes from "(start)" to "(start, end)".
        cluster = {
            "app.Order": _make_cluster(
                "Order",
                commands={"app.PlaceOrder": _em_command("PlaceOrder")},
                events={"app.OrderPlaced": _em_event("OrderPlaced")},
            )
        }
        left_ir = _minimal_ir(
            clusters=cluster,
            flows={
                "domain_services": {},
                "process_managers": {
                    "app.FulfillmentPM": _em_process_manager(
                        "FulfillmentPM",
                        {
                            _em_type("OrderPlaced"): {"start": True},
                            _em_type("NothingRaisesThis"): {"end": False},
                        },
                    )
                },
                "subscribers": {},
            },
        )
        right_ir = copy.deepcopy(left_ir)
        right_ir["flows"]["process_managers"]["app.FulfillmentPM"]["handlers"][
            _em_type("NothingRaisesThis")
        ] = {"end": True}
        result = self._run(tmp_path, left_ir, right_ir)
        assert "  ~ automation FulfillmentPM" in _changed_lines(result.output)

    def test_a_projector_retargeted_to_another_projection_is_reported(self, tmp_path):
        # Both read models stay and the projector keeps its route, so it is
        # drawn in the same slice on both sides. What changed is the projection
        # it feeds, which the node label carries ("Proj1 → OldView" becomes
        # "Proj1 → NewView"). The diff reports it as removed from one projection
        # group and added to the other, so only the label says the node moved.
        clusters = {
            "app.Order": _make_cluster(
                "Order",
                commands={"app.PlaceOrder": _em_command("PlaceOrder")},
                events={"app.OrderPlaced": _em_event("OrderPlaced")},
            )
        }

        def _projector(projection_name):
            return _em_projector(
                "Proj1",
                projection_name,
                handlers={_em_type("OrderPlaced"): ["on_placed"]},
            )

        left_ir = _minimal_ir(
            clusters=clusters,
            projections={
                "app.OldView": _em_projection_group(
                    "OldView", projectors={"app.Proj1": _projector("OldView")}
                ),
                "app.NewView": _em_projection_group("NewView"),
            },
        )
        right_ir = _minimal_ir(
            clusters=clusters,
            projections={
                "app.OldView": _em_projection_group("OldView"),
                "app.NewView": _em_projection_group(
                    "NewView", projectors={"app.Proj1": _projector("NewView")}
                ),
            },
        )
        result = self._run(tmp_path, left_ir, right_ir)
        assert "  ~ read model NewView: projector Proj1 changed" in _changed_lines(
            result.output
        )
        assert not any("Proj1" in ln for ln in _added_lines(result.output))
        assert not any("Proj1" in ln for ln in _removed_lines(result.output))

    def _two_event_order_ir(self, order_events):
        """Build an Order cluster with a handler and a projector wired to both events.

        Both consumers key on OrderPlaced and OrderShipped, so each is one node
        drawn from two edges. Varying *order_events* moves one edge without
        touching either consumer's own handler map.
        """
        handlers = {
            _em_type("OrderPlaced"): ["on_placed"],
            _em_type("OrderShipped"): ["on_shipped"],
        }
        return _minimal_ir(
            clusters={
                "app.Order": _make_cluster(
                    "Order",
                    commands={"app.PlaceOrder": _em_command("PlaceOrder")},
                    events=order_events,
                    event_handlers={
                        "app.Notifier": _em_event_handler("Notifier", handlers)
                    },
                )
            },
            projections={
                "app.OrderSummary": _em_projection_group(
                    "OrderSummary",
                    projectors={
                        "app.Proj1": _em_projector(
                            "Proj1", "OrderSummary", handlers=handlers
                        )
                    },
                )
            },
        )

    def test_losing_one_of_two_same_cluster_edges_is_reported_as_the_event(
        self, tmp_path
    ):
        # Both consumers keep their edge from OrderPlaced. Their nodes, their
        # labels and their slice are the same on both sides. Only OrderShipped
        # is gone, so the lost edge surfaces as the
        # removed event and the diff reports neither consumer.
        left_ir = self._two_event_order_ir(
            {
                "app.OrderPlaced": _em_event("OrderPlaced"),
                "app.OrderShipped": _em_event("OrderShipped"),
            }
        )
        right_ir = self._two_event_order_ir(
            {"app.OrderPlaced": _em_event("OrderPlaced")}
        )
        result = self._run(tmp_path, left_ir, right_ir)
        changed = _changed_lines(result.output)
        assert "  ~ slice Order: event OrderShipped removed" in changed
        assert not any("Notifier" in ln for ln in changed)
        assert not any("Proj1" in ln for ln in changed)

    def test_a_second_same_cluster_event_turning_into_a_fact_event_is_reported(
        self, tmp_path
    ):
        # OrderShipped stays in the cluster and becomes a fact event, which the
        # diagram does not draw. The consumers keep their
        # OrderPlaced edge, so the change again shows on the event line alone.
        left_ir = self._two_event_order_ir(
            {
                "app.OrderPlaced": _em_event("OrderPlaced"),
                "app.OrderShipped": _em_event("OrderShipped"),
            }
        )
        right_ir = self._two_event_order_ir(
            {
                "app.OrderPlaced": _em_event("OrderPlaced"),
                "app.OrderShipped": _em_event("OrderShipped", is_fact_event=True),
            }
        )
        result = self._run(tmp_path, left_ir, right_ir)
        changed = _changed_lines(result.output)
        assert (
            "  ~ slice Order: event OrderShipped removed (now a fact event)" in changed
        )
        assert not any("Notifier" in ln for ln in changed)
        assert not any("Proj1" in ln for ln in changed)

    def test_gaining_a_second_same_cluster_edge_is_reported_as_the_event(
        self, tmp_path
    ):
        # The mirror by direction: OrderShipped is added and both consumers
        # already route to it, so each gains an edge without moving its node.
        # The gained edge reads as the added event.
        left_ir = self._two_event_order_ir(
            {"app.OrderPlaced": _em_event("OrderPlaced")}
        )
        right_ir = self._two_event_order_ir(
            {
                "app.OrderPlaced": _em_event("OrderPlaced"),
                "app.OrderShipped": _em_event("OrderShipped"),
            }
        )
        result = self._run(tmp_path, left_ir, right_ir)
        changed = _changed_lines(result.output)
        assert "  ~ slice Order: event OrderShipped added" in changed
        assert not any("Notifier" in ln for ln in changed)
        assert not any("Proj1" in ln for ln in changed)


def _good_file(tmp_path, name="good.json"):
    return _write_ir(tmp_path, name, _minimal_ir())


def _bad_json_file(tmp_path, name="bad.json"):
    path = tmp_path / name
    path.write_text("not json", encoding="utf-8")
    return str(path)


def _module_file(tmp_path, source):
    path = tmp_path / "broken_domain.py"
    path.write_text(source, encoding="utf-8")
    return str(path)


_BROKEN_INIT_SOURCE = (
    Path(__file__).parent / "domain_sources" / "broken_init_domain.py"
).read_text(encoding="utf-8")


def _raw_file(tmp_path, content, name="raw.json"):
    path = tmp_path / name
    path.write_bytes(content)
    return str(path)


def _baseline(protean_dir, content):
    # Writes the auto-baseline and adds no arguments to the command line.
    (protean_dir / "ir.json").write_bytes(content)
    return []


# Each case builds the command line from (tmp_path, protean_dir) and names the
# text the error must print on stderr.
_ERROR_CASES = {
    "unknown option": (lambda t, d: ["--no-such-flag"], "No such option"),
    "missing --left file": (
        lambda t, d: ["-l", str(t / "missing.json"), "-r", _good_file(t)],
        "file not found or not a regular file",
    ),
    "unreadable file (a directory)": (
        lambda t, d: ["-l", str(t), "-r", _good_file(t)],
        "file not found or not a regular file",
    ),
    "invalid JSON on the left": (
        lambda t, d: ["-l", _bad_json_file(t), "-r", _good_file(t)],
        "invalid JSON in",
    ),
    "invalid JSON on the right": (
        lambda t, d: ["-l", _good_file(t), "-r", _bad_json_file(t)],
        "invalid JSON in",
    ),
    "--base without --domain": (
        lambda t, d: ["--base", "HEAD"],
        "--base requires --domain",
    ),
    "--base with --left": (
        lambda t, d: ["--base", "HEAD", "-d", "publishing7.py", "-l", _good_file(t)],
        "--base cannot be combined with --left/--right",
    ),
    "--base with --right": (
        lambda t, d: ["--base", "HEAD", "-d", "publishing7.py", "-r", _good_file(t)],
        "--base cannot be combined with --left/--right",
    ),
    "--left with --domain": (
        lambda t, d: ["-l", _good_file(t), "-r", _good_file(t), "-d", "x"],
        "--left and --domain are mutually exclusive",
    ),
    "--left without --right": (
        lambda t, d: ["-l", _good_file(t)],
        "--right is required when using --left",
    ),
    "neither --left nor --domain": (
        lambda t, d: ["-r", _good_file(t)],
        "provide either --left or --domain",
    ),
    "invalid --format": (
        lambda t, d: ["-l", _good_file(t), "-r", _good_file(t), "-f", "bogus"],
        "invalid --format: 'bogus'. Choose from: text, json, event-model",
    ),
    "missing auto-baseline": (
        lambda t, d: ["-d", "publishing7.py"],
        "No materialized IR found",
    ),
    "--base commit that does not exist": (
        lambda t, d: ["-d", "publishing7.py", "--base", "no_such_ref_xyz"],
        "from commit 'no_such_ref_xyz'",
    ),
    "--domain that does not load": (
        lambda t, d: ["-d", "no_such_module_xyz.py", "-r", _good_file(t)],
        "Error loading Protean domain",
    ),
    "--domain that raises at import": (
        lambda t, d: [
            "-d",
            _module_file(t, "raise RuntimeError('boom')"),
            "-r",
            _good_file(t),
        ],
        "Error loading Protean domain: RuntimeError: boom",
    ),
    "--domain with a syntax error": (
        lambda t, d: ["-d", _module_file(t, "def broken(:"), "-r", _good_file(t)],
        "Error loading Protean domain: SyntaxError",
    ),
    "--left file that is not UTF-8": (
        lambda t, d: ["-l", _raw_file(t, b"\xff\xfe"), "-r", _good_file(t)],
        "could not read",
    ),
    "--left file that is a JSON list": (
        lambda t, d: ["-l", _raw_file(t, b"[]"), "-r", _good_file(t)],
        "IR file is not a JSON object",
    ),
    "auto-baseline that is a JSON list": (
        lambda t, d: [*_baseline(d, b"[]"), "-d", "publishing7.py"],
        "is not a JSON object",
    ),
    "auto-baseline that is not UTF-8": (
        lambda t, d: [*_baseline(d, b"\xff"), "-d", "publishing7.py"],
        "Could not read",
    ),
}


@pytest.mark.no_test_domain
class TestDiffErrorsExit2:
    @pytest.fixture(autouse=True)
    def _setup(self, tmp_path, monkeypatch):
        import protean.cli.ir
        from tests.shared import change_working_directory_to

        # A spy, not a stub: the diff still runs if called, and the tests
        # assert it was never called.
        self._diff_calls = []
        real_diff_ir = protean.cli.ir.diff_ir

        def diff_ir_spy(*args, **kwargs):
            self._diff_calls.append(args)
            return real_diff_ir(*args, **kwargs)

        monkeypatch.setattr(protean.cli.ir, "diff_ir", diff_ir_spy)

        original_path = sys.path[:]
        cwd = Path.cwd()
        change_working_directory_to("test7")
        self._tmp = tmp_path
        self._protean_dir = tmp_path / ".protean"
        self._protean_dir.mkdir()
        yield
        sys.path[:] = original_path
        os.chdir(cwd)

    def _run(self, case, strictness=None, extra=()):
        build, _ = _ERROR_CASES[case]
        if strictness is not None:
            (self._protean_dir / "config.toml").write_text(
                f'[compatibility]\nstrictness = "{strictness}"\n', encoding="utf-8"
            )
        args = [
            "ir",
            "diff",
            "--dir",
            str(self._protean_dir),
            *extra,
            *build(self._tmp, self._protean_dir),
        ]
        return runner.invoke(app, args)

    def _assert_usage_error(self, result, case):
        _, message = _ERROR_CASES[case]
        assert result.exit_code == 2, result.output
        assert isinstance(result.exception, SystemExit)
        assert message in " ".join(result.stderr.split())
        assert result.stdout == ""
        assert self._diff_calls == []

    @pytest.mark.parametrize("strictness", [None, "strict", "warn", "off"])
    @pytest.mark.parametrize("case", list(_ERROR_CASES))
    def test_error_exits_2_on_stderr(self, case, strictness):
        self._assert_usage_error(self._run(case, strictness), case)

    @pytest.mark.parametrize("case", list(_ERROR_CASES))
    def test_error_keeps_stdout_empty_under_json(self, case):
        self._assert_usage_error(self._run(case, extra=("-f", "json")), case)

    @pytest.mark.parametrize(
        "content",
        [
            "{ invalid toml }",
            '[compatibility]\nstrictness = "lenient"\n',
            "[compatibility]\nstrictness = []\n",
        ],
    )
    def test_malformed_config_exits_2_on_stderr(self, content):
        (self._protean_dir / "config.toml").write_text(content, encoding="utf-8")
        result = runner.invoke(
            app,
            [
                "ir",
                "diff",
                "--dir",
                str(self._protean_dir),
                "-l",
                _good_file(self._tmp),
                "-r",
                _good_file(self._tmp),
            ],
        )
        assert result.exit_code == 2
        assert "Invalid .protean/config.toml" in result.stderr
        assert result.stdout == ""
        assert self._diff_calls == []

    @pytest.mark.parametrize(
        "target", ["protean.cli.ir.load_config", "protean.cli.ir.load_stored_ir"]
    )
    def test_unsearchable_protean_dir_exits_2_on_stderr(self, target):
        # Before Python 3.14, the existence checks in both loaders raise
        # PermissionError when the directory is not searchable.
        with patch(target, side_effect=PermissionError("Permission denied")):
            result = runner.invoke(
                app,
                ["ir", "diff", "--dir", str(self._protean_dir), "-d", "publishing7.py"],
            )
        assert result.exit_code == 2, result.output
        assert "Permission denied" in result.stderr
        assert result.stdout == ""

    def test_argument_errors_are_checked_before_config(self):
        # A malformed config must not hide a bad command line.
        (self._protean_dir / "config.toml").write_text(
            "{ invalid toml }", encoding="utf-8"
        )
        result = runner.invoke(
            app, ["ir", "diff", "--dir", str(self._protean_dir), "--base", "HEAD"]
        )
        assert result.exit_code == 2
        assert "--base requires --domain" in result.stderr
        assert "config.toml" not in result.stderr
        assert self._diff_calls == []

    @pytest.mark.parametrize("strictness", ["strict", "off"])
    @pytest.mark.parametrize("mode", ["git baseline", "auto-baseline"])
    def test_domain_load_error_after_a_good_baseline_exits_2(self, mode, strictness):
        # The baseline loads, so the failure comes from the domain side.
        (self._protean_dir / "config.toml").write_text(
            f'[compatibility]\nstrictness = "{strictness}"\n', encoding="utf-8"
        )
        if mode == "git baseline":
            commit_ir(self._tmp, _minimal_ir())
            os.chdir(self._tmp)
            args = ["ir", "diff", "--dir", ".protean", "--base", "HEAD"]
        else:
            (self._protean_dir / "ir.json").write_text(
                json.dumps(_minimal_ir()), encoding="utf-8"
            )
            args = ["ir", "diff", "--dir", str(self._protean_dir)]
        args += ["-d", "no_such_module_xyz.py"]
        result = runner.invoke(app, args)
        assert result.exit_code == 2, result.output
        assert "Error loading Protean domain" in result.stderr
        assert result.stdout == ""
        assert self._diff_calls == []

    @pytest.mark.parametrize("strictness", ["strict", "off"])
    def test_missing_right_file_after_a_good_domain_exits_2(self, strictness):
        (self._protean_dir / "config.toml").write_text(
            f'[compatibility]\nstrictness = "{strictness}"\n', encoding="utf-8"
        )
        result = runner.invoke(
            app,
            [
                "ir",
                "diff",
                "--dir",
                str(self._protean_dir),
                "-d",
                "publishing7.py",
                "-r",
                str(self._tmp / "missing.json"),
            ],
        )
        assert result.exit_code == 2, result.output
        assert "file not found or not a regular file" in " ".join(result.stderr.split())
        assert result.stdout == ""
        assert self._diff_calls == []

    @pytest.mark.parametrize(
        "bad_ir", [{"clusters": []}, {"clusters": {"app.Order": 5}}]
    )
    def test_ir_without_the_ir_structure_exits_2(self, bad_ir):
        left = _write_ir(self._tmp, "bad_shape.json", bad_ir)
        result = runner.invoke(
            app,
            [
                "ir",
                "diff",
                "--dir",
                str(self._protean_dir),
                "-l",
                left,
                "-r",
                _good_file(self._tmp),
            ],
        )
        assert result.exit_code == 2, result.output
        assert "does not have the IR structure" in " ".join(result.stderr.split())
        assert result.stdout == ""
        # The diff ran and rejected the IR, so the spy sees calls.
        assert len(self._diff_calls) == 1

    @pytest.mark.parametrize(
        "bad_ir",
        [
            _minimal_ir(
                clusters={"app.Order": dict(_make_cluster("Order"), events=[])}
            ),
            _minimal_ir(projections={"app.P": {"projection": {}, "projectors": [1]}}),
        ],
    )
    def test_ir_only_the_event_model_renderer_rejects_exits_2(self, bad_ir):
        # The comparison accepts these shapes. Only the renderer reads them.
        right = _write_ir(self._tmp, "bad_shape.json", bad_ir)
        result = runner.invoke(
            app,
            [
                "ir",
                "diff",
                "--dir",
                str(self._protean_dir),
                "-l",
                _good_file(self._tmp),
                "-r",
                right,
                "--format",
                "event-model",
            ],
        )
        assert result.exit_code == 2, result.output
        assert "does not have the IR structure" in " ".join(result.stderr.split())
        assert result.stdout == ""

    def test_ir_only_the_text_renderer_rejects_exits_2(self):
        # The comparison accepts a diagnostic without a message. Only the text
        # renderer reads the message.
        right = _write_ir(
            self._tmp,
            "bad_shape.json",
            _minimal_ir(diagnostics=[{"code": "X", "element": "app.Order"}]),
        )
        result = runner.invoke(
            app,
            [
                "ir",
                "diff",
                "--dir",
                str(self._protean_dir),
                "-l",
                _good_file(self._tmp),
                "-r",
                right,
            ],
        )
        assert result.exit_code == 2, result.output
        assert "does not have the IR structure" in " ".join(result.stderr.split())
        assert result.stdout == ""

    def test_ir_without_the_ir_structure_exits_0_under_off(self):
        # Under off the comparison does not run, so only it can reject this IR.
        (self._protean_dir / "config.toml").write_text(
            '[compatibility]\nstrictness = "off"\n', encoding="utf-8"
        )
        left = _write_ir(self._tmp, "bad_shape.json", {"clusters": []})
        result = runner.invoke(
            app,
            [
                "ir",
                "diff",
                "--dir",
                str(self._protean_dir),
                "-l",
                left,
                "-r",
                _good_file(self._tmp),
            ],
        )
        assert result.exit_code == 0, result.output
        assert "Compatibility checking is disabled" in result.stdout
        assert self._diff_calls == []

    def test_domain_init_error_exits_2(self, monkeypatch):
        # The aggregate names an entity that does not exist, so init fails.
        monkeypatch.delitem(sys.modules, "broken_domain", raising=False)
        domain_file = _module_file(self._tmp, _BROKEN_INIT_SOURCE)
        result = runner.invoke(
            app,
            [
                "ir",
                "diff",
                "--dir",
                str(self._protean_dir),
                "-d",
                domain_file,
                "-r",
                _good_file(self._tmp),
            ],
        )
        sys.modules.pop("broken_domain", None)
        assert result.exit_code == 2
        stderr = " ".join(result.stderr.split())
        assert "Error initialising Protean domain" in stderr
        assert "NoSuchEntity" in stderr
        assert result.stdout == ""


@pytest.mark.no_test_domain
class TestDiffResultCodesAcrossFormats:
    def _pair(self, tmp_path, kind):
        cluster = {"app.Order": _make_cluster("Order")}
        if kind == "none":
            left_ir, right_ir = _minimal_ir(), _minimal_ir()
        elif kind == "breaking":
            left_ir, right_ir = _minimal_ir(clusters=cluster), _minimal_ir()
        else:
            left_ir, right_ir = _minimal_ir(), _minimal_ir(clusters=cluster)
        return (
            _write_ir(tmp_path, "left.json", left_ir),
            _write_ir(tmp_path, "right.json", right_ir),
        )

    @pytest.mark.parametrize("format", ["text", "json", "event-model"])
    @pytest.mark.parametrize(
        "kind, strictness, expected",
        [
            ("none", "strict", 0),
            ("breaking", "strict", 1),
            ("non_breaking", "strict", 3),
            ("breaking", "warn", 0),
            ("non_breaking", "warn", 3),
        ],
    )
    def test_result_code(self, tmp_path, format, kind, strictness, expected):
        protean_dir = tmp_path / ".protean"
        protean_dir.mkdir()
        (protean_dir / "config.toml").write_text(
            f'[compatibility]\nstrictness = "{strictness}"\n', encoding="utf-8"
        )
        left, right = self._pair(tmp_path, kind)
        result = runner.invoke(
            app,
            [
                "ir",
                "diff",
                "--dir",
                str(protean_dir),
                "-l",
                left,
                "-r",
                right,
                "-f",
                format,
            ],
        )
        assert result.exit_code == expected, result.output
        assert result.stderr == ""


class TestSharedTypesOutput:
    def _output(self, tmp_path, left_ir, right_ir):
        left = _write_ir(tmp_path, "left.json", left_ir)
        right = _write_ir(tmp_path, "right.json", right_ir)
        return runner.invoke(app, ["ir", "diff", "-l", left, "-r", right]).output

    def test_an_added_type_prints_under_its_heading(self, tmp_path):
        entry = {"name": "OrderId", "targets": [], "type": "String"}
        output = self._output(
            tmp_path, _minimal_ir(), _minimal_ir(shared_types={"app.OrderId": entry})
        )
        _, heading, rest = output.partition("Shared Types")
        assert heading
        assert "OrderId" in rest

    def test_a_changed_type_prints_each_changed_option(self, tmp_path):
        def ir(max_length):
            entry = {"max_length": max_length, "name": "OrderId", "type": "String"}
            return _minimal_ir(shared_types={"app.OrderId": entry})

        output = self._output(tmp_path, ir(8), ir(10))
        assert "~ max_length: 8 → 10" in output.partition("Shared Types")[2]

    def test_a_changed_option_with_brackets_prints_as_written(self, tmp_path):
        def ir(pattern):
            entry = {"name": "Slug", "pattern": pattern, "type": "String"}
            return _minimal_ir(shared_types={"app.Slug": entry})

        output = self._output(tmp_path, ir("[a-z]+"), ir("[a-f]+"))
        assert "~ pattern: [a-z]+ → [a-f]+" in output.partition("Shared Types")[2]

    def test_no_shared_type_prints_no_heading(self, tmp_path):
        output = self._output(tmp_path, _minimal_ir(), _minimal_ir(ir_version="0.2.0"))
        assert "Shared Types" not in output
