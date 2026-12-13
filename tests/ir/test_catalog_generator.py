from __future__ import annotations

import re

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.fields import field
from protean.ir.builder import IRBuilder
from protean.ir.generators.catalog import (
    _constraints_summary,
    _render_field_table,
    build_event_catalog,
    generate_catalog,
)


def _field(
    kind: str = "standard",
    ftype: str = "String",
    *,
    required: bool = False,
    identifier: bool = False,
    unique: bool = False,
    max_length: int | None = None,
    min_length: int | None = None,
    min_value: float | None = None,
    max_value: float | None = None,
    choices: list[str] | None = None,
    target: str | None = None,
) -> dict:
    f: dict = {"kind": kind, "type": ftype}
    if required:
        f["required"] = True
    if identifier:
        f["identifier"] = True
    if unique:
        f["unique"] = True
    if max_length is not None:
        f["max_length"] = max_length
    if min_length is not None:
        f["min_length"] = min_length
    if min_value is not None:
        f["min_value"] = min_value
    if max_value is not None:
        f["max_value"] = max_value
    if choices is not None:
        f["choices"] = choices
    if target is not None:
        f["target"] = target
        f["kind"] = kind
    return f


def _event(
    fqn: str,
    *,
    type_str: str = "",
    version: int = 1,
    published: bool = False,
    is_fact_event: bool = False,
    fields: dict | None = None,
) -> dict:
    name = fqn.rsplit(".", 1)[-1]
    return {
        fqn: {
            "__type__": type_str or f"Test.{name}.v{version}",
            "__version__": version,
            "element_type": "EVENT",
            "fields": fields or {},
            "fqn": fqn,
            "is_fact_event": is_fact_event,
            "name": name,
            "published": published,
        }
    }


def _command(
    fqn: str,
    *,
    type_str: str = "",
    version: int = 1,
    fields: dict | None = None,
) -> dict:
    name = fqn.rsplit(".", 1)[-1]
    return {
        fqn: {
            "__type__": type_str or f"Test.{name}.v{version}",
            "__version__": version,
            "element_type": "COMMAND",
            "fields": fields or {},
            "fqn": fqn,
            "name": name,
        }
    }


def _cluster(
    fqn: str,
    *,
    events: dict | None = None,
    commands: dict | None = None,
) -> dict:
    name = fqn.rsplit(".", 1)[-1]
    return {
        fqn: {
            "aggregate": {
                "element_type": "AGGREGATE",
                "fields": {},
                "fqn": fqn,
                "name": name,
                "options": {},
                "invariants": {"pre": [], "post": []},
            },
            "events": events or {},
            "commands": commands or {},
            "command_handlers": {},
            "event_handlers": {},
            "entities": {},
            "value_objects": {},
        }
    }


def _ir(
    *,
    clusters: dict | None = None,
    contracts: dict | None = None,
) -> dict:
    ir: dict = {"clusters": clusters or {}}
    if contracts is not None:
        ir["contracts"] = contracts
    return ir


class TestEmptyIR:
    @pytest.mark.parametrize(
        "ir",
        [
            pytest.param({}, id="empty_ir"),
            pytest.param({"clusters": {}}, id="empty_clusters"),
        ],
    )
    def test_no_clusters_says_so(self, ir):
        assert "No clusters found" in generate_catalog(ir)


class TestFieldTable:
    def test_empty_fields(self):
        lines = _render_field_table({})
        assert "_No fields._" in lines[0]

    def test_single_field(self):
        fields = {"name": _field(required=True)}
        lines = _render_field_table(fields)
        table_text = "\n".join(lines)
        assert "| name | String | Yes |" in table_text

    def test_multiple_fields_sorted(self):
        fields = {
            "z_field": _field(),
            "a_field": _field(required=True),
        }
        lines = _render_field_table(fields)
        table_text = "\n".join(lines)
        a_pos = table_text.index("a_field")
        z_pos = table_text.index("z_field")
        assert a_pos < z_pos

    def test_identifier_field(self):
        fields = {"id": _field("auto", "Auto", identifier=True)}
        lines = _render_field_table(fields)
        table_text = "\n".join(lines)
        assert "identifier" in table_text


class TestConstraintsSummary:
    def test_no_constraints(self):
        result = _constraints_summary(_field())
        assert result == "\u2014"

    def test_identifier(self):
        result = _constraints_summary(_field(identifier=True))
        assert "identifier" in result

    def test_unique_not_identifier(self):
        result = _constraints_summary(_field(unique=True))
        assert "unique" in result

    def test_unique_suppressed_when_identifier(self):
        result = _constraints_summary(_field(identifier=True, unique=True))
        assert "unique" not in result

    def test_max_length(self):
        result = _constraints_summary(_field(max_length=100))
        assert "max_length=100" in result

    def test_min_value(self):
        result = _constraints_summary(_field(min_value=0.0))
        assert "min_value=0.0" in result

    def test_choices(self):
        result = _constraints_summary(_field(choices=["PENDING", "CONFIRMED"]))
        assert "choices=" in result
        assert "PENDING" in result

    def test_min_length(self):
        result = _constraints_summary(_field(min_length=3))
        assert "min_length=3" in result

    def test_max_value(self):
        result = _constraints_summary(_field(max_value=999.99))
        assert "max_value=999.99" in result

    def test_multiple_constraints(self):
        result = _constraints_summary(_field(max_length=100, min_value=1))
        assert "max_length=100" in result
        assert "min_value=1" in result

    def test_exclusive_bounds(self):
        f = _field("standard", "Integer")
        f["less_than"] = 10
        f["greater_than"] = 0
        result = _constraints_summary(f)
        assert "less_than=10" in result
        assert "greater_than=0" in result

    def test_pattern(self):
        f = _field()
        f["pattern"] = "[A-Z]+"
        assert "pattern=[A-Z]+" in _constraints_summary(f)

    def test_an_undeclared_key_is_left_out(self):
        result = _constraints_summary(_field(max_length=5))
        for key in ("less_than", "greater_than", "pattern"):
            assert key not in result


class TestPipeInATableCell:
    def test_a_pipe_in_a_pattern_is_escaped(self):
        f = _field()
        f["pattern"] = "A|B"
        row = next(line for line in _render_field_table({"code": f}) if "code" in line)
        assert r"pattern=A\|B" in row
        # Four columns give five unescaped pipes.
        assert len(re.findall(r"(?<!\\)\|", row)) == 5

    def test_a_pipe_in_a_choice_is_escaped(self):
        f = _field(choices=["x|y", "z"])
        row = next(line for line in _render_field_table({"kind": f}) if "kind" in line)
        assert r"x\|y" in row
        assert len(re.findall(r"(?<!\\)\|", row)) == 5


class TestCatalogOfADomain:
    def test_an_event_row_shows_the_bound_and_the_escaped_pattern(self, test_domain):
        class Order(BaseAggregate):
            name: str = field(max_length=50)

        class OrderPlaced(BaseEvent):
            count: int = field(less_than=10)
            code: str = field(pattern="A|B|C")

        test_domain.register(Order)
        test_domain.register(OrderPlaced, part_of=Order)
        test_domain.init(traverse=False)

        lines = generate_catalog(IRBuilder(test_domain).build()).splitlines()

        assert "| count | Integer | Yes | less_than=10 |" in lines
        assert r"| code | String | Yes | min_length=1, pattern=A\|B\|C |" in lines


class TestEventRendering:
    def test_event_heading(self):
        evts = _event("app.OrderPlaced")
        ir = _ir(clusters=_cluster("app.Order", events=evts))
        result = generate_catalog(ir)
        assert "#### OrderPlaced" in result

    def test_event_type_string(self):
        evts = _event("app.OrderPlaced", type_str="Test.OrderPlaced.v1")
        ir = _ir(clusters=_cluster("app.Order", events=evts))
        result = generate_catalog(ir)
        assert "`Test.OrderPlaced.v1`" in result

    def test_event_version(self):
        evts = _event("app.OrderPlaced", version=2)
        ir = _ir(clusters=_cluster("app.Order", events=evts))
        result = generate_catalog(ir)
        assert "**Version**: 2" in result

    @pytest.mark.parametrize(
        "published, expected",
        [
            pytest.param(True, "**Published**: Yes", id="published"),
            pytest.param(False, "**Published**: No", id="not_published"),
        ],
    )
    def test_event_published_flag(self, published, expected):
        evts = _event("app.OrderPlaced", published=published)
        ir = _ir(clusters=_cluster("app.Order", events=evts))
        result = generate_catalog(ir)
        assert expected in result

    def test_fact_event_flag(self):
        evts = _event("app.OrderFact", is_fact_event=True)
        ir = _ir(clusters=_cluster("app.Order", events=evts))
        result = generate_catalog(ir)
        assert "**Fact Event**: Yes" in result

    def test_event_fields_table(self):
        evts = _event(
            "app.OrderPlaced",
            fields={
                "order_id": _field("identifier", "Identifier", required=True),
                "total": _field(required=True, ftype="Float"),
            },
        )
        ir = _ir(clusters=_cluster("app.Order", events=evts))
        result = generate_catalog(ir)
        assert "| order_id |" in result
        assert "| total |" in result

    def test_event_no_fields(self):
        evts = _event("app.EmptyEvent")
        ir = _ir(clusters=_cluster("app.Order", events=evts))
        result = generate_catalog(ir)
        assert "_No fields._" in result


class TestCommandRendering:
    def test_command_heading(self):
        cmds = _command("app.PlaceOrder")
        ir = _ir(clusters=_cluster("app.Order", commands=cmds))
        result = generate_catalog(ir)
        assert "#### PlaceOrder" in result

    def test_command_type_string(self):
        cmds = _command("app.PlaceOrder", type_str="Test.PlaceOrder.v1")
        ir = _ir(clusters=_cluster("app.Order", commands=cmds))
        result = generate_catalog(ir)
        assert "`Test.PlaceOrder.v1`" in result

    def test_command_version(self):
        cmds = _command("app.PlaceOrder", version=3)
        ir = _ir(clusters=_cluster("app.Order", commands=cmds))
        result = generate_catalog(ir)
        assert "**Version**: 3" in result

    def test_command_no_published_flag(self):
        cmds = _command("app.PlaceOrder")
        ir = _ir(clusters=_cluster("app.Order", commands=cmds))
        result = generate_catalog(ir)
        assert "Published" not in result
        assert "Fact Event" not in result

    def test_command_fields_table(self):
        cmds = _command(
            "app.PlaceOrder",
            fields={
                "customer_name": _field(required=True, max_length=100),
            },
        )
        ir = _ir(clusters=_cluster("app.Order", commands=cmds))
        result = generate_catalog(ir)
        assert "| customer_name |" in result
        assert "max_length=100" in result


class TestClusterGrouping:
    def test_cluster_heading(self):
        ir = _ir(
            clusters=_cluster(
                "app.Order",
                events=_event("app.OrderPlaced"),
            )
        )
        result = generate_catalog(ir)
        assert "## Order (`app.Order`)" in result

    def test_events_section_heading(self):
        ir = _ir(
            clusters=_cluster(
                "app.Order",
                events=_event("app.OrderPlaced"),
            )
        )
        result = generate_catalog(ir)
        assert "### Events" in result

    def test_commands_section_heading(self):
        ir = _ir(
            clusters=_cluster(
                "app.Order",
                commands=_command("app.PlaceOrder"),
            )
        )
        result = generate_catalog(ir)
        assert "### Commands" in result

    def test_no_events_section_when_none(self):
        ir = _ir(
            clusters=_cluster(
                "app.Order",
                commands=_command("app.PlaceOrder"),
            )
        )
        result = generate_catalog(ir)
        assert "### Events" not in result

    def test_no_commands_section_when_none(self):
        ir = _ir(
            clusters=_cluster(
                "app.Order",
                events=_event("app.OrderPlaced"),
            )
        )
        result = generate_catalog(ir)
        assert "### Commands" not in result

    def test_multiple_clusters(self):
        clusters = {
            **_cluster("app.Order", events=_event("app.OrderPlaced")),
            **_cluster("app.Payment", events=_event("app.PaymentConfirmed")),
        }
        ir = _ir(clusters=clusters)
        result = generate_catalog(ir)
        assert "## Order" in result
        assert "## Payment" in result


class TestContractSummary:
    def test_contracts_table(self):
        evts = _event("app.OrderPlaced", published=True)
        contracts = {
            "events": [
                {
                    "fqn": "app.OrderPlaced",
                    "type": "Test.OrderPlaced.v1",
                    "version": 1,
                }
            ]
        }
        ir = _ir(
            clusters=_cluster("app.Order", events=evts),
            contracts=contracts,
        )
        result = generate_catalog(ir)
        assert "## Published Event Contracts" in result
        assert "| OrderPlaced |" in result
        assert "`Test.OrderPlaced.v1`" in result

    def test_multiple_contracts_sorted(self):
        contracts = {
            "events": [
                {"fqn": "app.PaymentConfirmed", "type": "T.PC.v1", "version": 1},
                {"fqn": "app.OrderPlaced", "type": "T.OP.v1", "version": 1},
            ]
        }
        ir = _ir(
            clusters=_cluster("app.Order"),
            contracts=contracts,
        )
        result = generate_catalog(ir)
        op_pos = result.index("OrderPlaced")
        pc_pos = result.index("PaymentConfirmed")
        assert op_pos < pc_pos

    @pytest.mark.parametrize(
        "contracts",
        [
            pytest.param(None, id="no_contracts"),
            pytest.param({"events": []}, id="empty_contracts_list"),
        ],
    )
    def test_no_published_contracts_no_section(self, contracts):
        ir = _ir(clusters=_cluster("app.Order"), contracts=contracts)
        result = generate_catalog(ir)
        assert "Published Event Contracts" not in result

    def test_separator_before_contracts(self):
        contracts = {
            "events": [{"fqn": "app.OrderPlaced", "type": "T.OP.v1", "version": 1}]
        }
        ir = _ir(
            clusters=_cluster("app.Order", events=_event("app.OrderPlaced")),
            contracts=contracts,
        )
        result = generate_catalog(ir)
        assert "---" in result


class TestFullIntegration:
    @pytest.fixture()
    def full_ir(self) -> dict:
        order_evts = {
            **_event(
                "app.OrderPlaced",
                type_str="Ordering.OrderPlaced.v1",
                published=True,
                fields={
                    "order_id": _field("identifier", "Identifier", required=True),
                    "customer_name": _field(required=True, max_length=100),
                    "total_amount": _field(required=True, ftype="Float"),
                },
            ),
            **_event(
                "app.OrderCancelled",
                type_str="Ordering.OrderCancelled.v1",
                published=True,
                fields={
                    "order_id": _field("identifier", "Identifier", required=True),
                    "reason": _field(),
                },
            ),
        }
        order_cmds = {
            **_command(
                "app.PlaceOrder",
                type_str="Ordering.PlaceOrder.v1",
                fields={
                    "customer_name": _field(required=True, max_length=100),
                    "items": _field("list", "List", required=True),
                },
            ),
            **_command(
                "app.CancelOrder",
                type_str="Ordering.CancelOrder.v1",
                fields={
                    "order_id": _field("identifier", "Identifier", required=True),
                    "reason": _field(max_length=500),
                },
            ),
        }
        payment_evts = _event(
            "app.PaymentConfirmed",
            type_str="Ordering.PaymentConfirmed.v1",
            published=True,
            fields={
                "order_id": _field("identifier", "Identifier", required=True),
                "amount": _field(required=True, ftype="Float"),
            },
        )
        payment_cmds = _command(
            "app.ConfirmPayment",
            type_str="Ordering.ConfirmPayment.v1",
            fields={
                "order_id": _field("identifier", "Identifier", required=True),
                "amount": _field(required=True, ftype="Float"),
            },
        )
        clusters = {
            **_cluster("app.Order", events=order_evts, commands=order_cmds),
            **_cluster("app.Payment", events=payment_evts, commands=payment_cmds),
        }
        contracts = {
            "events": [
                {
                    "fqn": "app.OrderPlaced",
                    "type": "Ordering.OrderPlaced.v1",
                    "version": 1,
                },
                {
                    "fqn": "app.OrderCancelled",
                    "type": "Ordering.OrderCancelled.v1",
                    "version": 1,
                },
                {
                    "fqn": "app.PaymentConfirmed",
                    "type": "Ordering.PaymentConfirmed.v1",
                    "version": 1,
                },
            ]
        }
        return _ir(clusters=clusters, contracts=contracts)

    def test_title(self, full_ir: dict):
        result = generate_catalog(full_ir)
        assert result.startswith("# Event & Command Catalog")

    def test_all_events(self, full_ir: dict):
        result = generate_catalog(full_ir)
        assert "OrderPlaced" in result
        assert "OrderCancelled" in result
        assert "PaymentConfirmed" in result

    def test_all_commands(self, full_ir: dict):
        result = generate_catalog(full_ir)
        assert "PlaceOrder" in result
        assert "CancelOrder" in result
        assert "ConfirmPayment" in result

    def test_field_tables(self, full_ir: dict):
        result = generate_catalog(full_ir)
        assert "| customer_name |" in result
        assert "| total_amount |" in result


def _evt(
    fqn: str,
    *,
    version: int = 1,
    part_of: str = "app.Order",
    type_str: str = "",
    deprecated: dict | bool | None = None,
    superseded_by: str | None = None,
    published: bool = False,
    is_fact_event: bool = False,
) -> dict:
    name = fqn.rsplit(".", 1)[-1]
    entry: dict = {
        "__type__": type_str or f"Shop.{name}.v{version}",
        "__version__": version,
        "element_type": "EVENT",
        "fields": {},
        "fqn": fqn,
        "name": name,
        "part_of": part_of,
        "is_fact_event": is_fact_event,
    }
    if deprecated is not None:
        entry["deprecated"] = deprecated
    if superseded_by is not None:
        entry["superseded_by"] = superseded_by
    if published:
        entry["published"] = True
    return {fqn: entry}


def _catalog_ir(
    *,
    events: dict,
    part_of: str = "app.Order",
    event_handlers: dict | None = None,
    projections: dict | None = None,
    process_managers: dict | None = None,
    upcasters: dict | None = None,
) -> dict:
    ir: dict = {
        "clusters": {
            part_of: {
                "events": events,
                "event_handlers": event_handlers or {},
            }
        }
    }
    if projections is not None:
        ir["projections"] = projections
    if process_managers is not None:
        ir["flows"] = {"process_managers": process_managers}
    if upcasters is not None:
        ir["upcasters"] = upcasters
    return ir


class TestBuildEventCatalog:
    def test_basic_entry_fields(self):
        ir = _catalog_ir(events=_evt("app.OrderPlaced", version=2))
        entries = build_event_catalog(ir)
        assert len(entries) == 1
        entry = entries[0]
        assert entry["name"] == "OrderPlaced"
        assert entry["fqn"] == "app.OrderPlaced"
        assert entry["aggregate"] == "app.Order"
        assert entry["type"] == "Shop.OrderPlaced.v2"
        assert entry["version"] == 2
        assert entry["deprecated"] is None
        assert entry["superseded_by"] is None
        assert entry["upcasters"] == []
        assert entry["consumers"] == []

    def test_deprecation_and_supersession(self):
        ir = _catalog_ir(
            events=_evt(
                "app.OrderCreated",
                deprecated={"since": "0.15", "removal": "0.18"},
                superseded_by="OrderPlaced",
            )
        )
        entry = build_event_catalog(ir)[0]
        assert entry["deprecated"] == {"since": "0.15", "removal": "0.18"}
        assert entry["superseded_by"] == "OrderPlaced"

    def test_upcaster_chain_matched_by_bare_name(self):
        # The IR keys upcasters by bare name and consumers by type string.
        ir = _catalog_ir(
            events=_evt("app.OrderPlaced", version=3),
            upcasters={
                "OrderPlaced": [
                    {"from_version": 1, "to_version": 2},
                    {"from_version": 2, "to_version": 3},
                ]
            },
        )
        entry = build_event_catalog(ir)[0]
        assert entry["upcasters"] == [
            {"from_version": 1, "to_version": 2},
            {"from_version": 2, "to_version": 3},
        ]

    def test_consumers_from_event_handlers_projectors_and_pms(self):
        ir = _catalog_ir(
            events=_evt("app.OrderPlaced", version=3),
            event_handlers={
                "app.OrderNotifications": {
                    "name": "OrderNotifications",
                    "handlers": {"Shop.OrderPlaced.v3": ["on_placed"]},
                }
            },
            projections={
                "app.OrderView": {
                    "projectors": {
                        "app.OrderViewProjector": {
                            "name": "OrderViewProjector",
                            "handlers": {"Shop.OrderPlaced.v3": ["on_placed"]},
                        }
                    }
                }
            },
            process_managers={
                "app.OrderSaga": {
                    "name": "OrderSaga",
                    # Process manager handler values are dicts, so the catalog reads
                    # only the keys.
                    "handlers": {"Shop.OrderPlaced.v3": {"methods": ["react"]}},
                }
            },
        )
        entry = build_event_catalog(ir)[0]
        assert entry["consumers"] == [
            "OrderNotifications",
            "OrderSaga",
            "OrderViewProjector",
        ]

    def test_unnamed_consumer_is_skipped(self):
        # Only hand-authored IR holds a handler with no "name". The catalog adds
        # no empty-string consumer for that handler.
        ir = _catalog_ir(
            events=_evt("app.OrderPlaced", version=3),
            event_handlers={
                "app.Anon": {"handlers": {"Shop.OrderPlaced.v3": ["on_placed"]}},
            },
        )
        entry = build_event_catalog(ir)[0]
        assert entry["consumers"] == []

    def test_consumers_matched_by_exact_type_string(self):
        ir = _catalog_ir(
            events=_evt("app.OrderPlaced", version=3),
            event_handlers={
                "app.Stale": {
                    "name": "Stale",
                    "handlers": {"Shop.OrderPlaced.v1": ["on_old"]},
                }
            },
        )
        entry = build_event_catalog(ir)[0]
        assert entry["consumers"] == []

    def test_entries_sorted_by_aggregate_then_type(self):
        ir = {
            "clusters": {
                "app.Order": {
                    "events": {
                        **_evt("app.Shipped", part_of="app.Order"),
                        **_evt("app.Placed", part_of="app.Order"),
                    },
                    "event_handlers": {},
                },
            }
        }
        entries = build_event_catalog(ir)
        types = [e["type"] for e in entries]
        assert types == sorted(types)

    def test_absent_upcasters_and_empty_ir(self):
        ir = _catalog_ir(events=_evt("app.OrderPlaced"))
        assert build_event_catalog(ir)[0]["upcasters"] == []
        assert build_event_catalog({}) == []
