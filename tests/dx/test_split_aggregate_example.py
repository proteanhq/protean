"""The split-aggregate after asset clears the ``AGGREGATE_TOO_LARGE`` its before asset reports.

``test_examples.py`` only initializes each asset. These tests also run the
after asset's event-driven hop. Both assets define ``Order``
aggregates and entities with the same names. Each asset runs under its own
``run_name``, which gives its registrations a separate namespace. The runner
works like the ones in ``test_examples.py`` and ``test_saga_flow_example.py``.
"""

from __future__ import annotations

import runpy
from pathlib import Path
from typing import Any

import pytest

from protean import dx
from protean.domain import Domain
from protean.ir.builder import IRBuilder

# The tests build their domains from package data and skip the autouse
# ``test_domain`` fixture and its setup cost.
pytestmark = pytest.mark.no_test_domain

PACK_ROOT = Path(str(dx.pack_files()))
ASSETS_DIR = PACK_ROOT / dx.SKILLS_DIR / "split-aggregate" / "assets"

# The runner executes an asset by path, so it needs the pack unpacked on disk.
# ``dx.pack_files()`` gives no filesystem root for a zip install. CI installs
# unzipped, so the module skips only for a zip install.
if not PACK_ROOT.is_dir():
    pytest.skip(
        "DX pack is not unpacked on disk; the split assets are executed by path",
        allow_module_level=True,
    )


def _load(asset_name: str, run_name: str) -> tuple[dict[str, Any], Domain]:
    """Run one asset and return its namespace and its initialized domain."""
    namespace = runpy.run_path(str(ASSETS_DIR / asset_name), run_name=run_name)
    domains = [value for value in namespace.values() if isinstance(value, Domain)]
    assert len(domains) == 1, f"{asset_name} must define exactly one Domain"
    domain = domains[0]
    domain.init(traverse=False)
    return namespace, domain


def _build_ir(asset_name: str, run_name: str) -> dict:
    _, domain = _load(asset_name, run_name)
    return IRBuilder(domain).build()


def _findings(ir: dict, code: str) -> list[dict]:
    return [d for d in ir["diagnostics"] if d["code"] == code]


def _warnings(ir: dict) -> list[tuple[str, str]]:
    return [
        (d["code"], d["element"])
        for d in ir["diagnostics"]
        if d["level"] in ("warning", "error")
    ]


def test_before_asset_reports_aggregate_too_large():
    ir = _build_ir("split_order_before.py", "_split_before_")

    findings = _findings(ir, "AGGREGATE_TOO_LARGE")
    assert len(findings) > 0, "the before asset must report AGGREGATE_TOO_LARGE"
    finding = findings[0]
    # Pin the full FQN, run_name prefix included, so a cross-contaminated Order
    # from the after asset cannot satisfy this.
    assert finding["element"] == "_split_before_.Order"
    assert finding["level"] == "info"
    # The skill teaches this count: six entities over a limit of five. A before
    # asset with five entities or fewer fails here.
    assert "6 entities" in finding["message"]


def test_before_asset_reports_no_warnings():
    # The before asset shows one problem in ``check``. A warning of its own would
    # hide which finding the lesson is about. Two such warnings are an unhandled
    # command and an aggregate that no command reaches.
    ir = _build_ir("split_order_before.py", "_split_before_warnings_")

    assert _warnings(ir) == []


def test_after_asset_clears_aggregate_too_large():
    ir = _build_ir("split_order_after.py", "_split_after_")

    assert _findings(ir, "AGGREGATE_TOO_LARGE") == [], (
        "the after asset splits Order into two aggregates of three entities "
        "each, so AGGREGATE_TOO_LARGE must not fire"
    )


def test_after_asset_clears_cross_aggregate_reference():
    ir = _build_ir("split_order_after.py", "_split_after_xref_")

    assert _findings(ir, "CROSS_AGGREGATE_REFERENCE") == [], (
        "the after asset links Shipment to Order by an Identifier field, not a "
        "Reference, so CROSS_AGGREGATE_REFERENCE must not fire"
    )


def test_after_asset_reports_no_warnings():
    # The skill tells readers to resolve what ``check`` reports. Its fix asset
    # therefore has no diagnostic of its own, at warning or advisory level. Such
    # diagnostics include an unhandled event, a command with no handler and an
    # aggregate with no write path. They also include a cross-cluster event
    # handler (``EVENT_HANDLER_FOREIGN_EVENT``) and a command name that
    # ``COMMAND_NOT_IMPERATIVE`` flags. The event handler avoids
    # ``EVENT_HANDLER_FOREIGN_EVENT`` because it is part of Order's cluster.
    ir = _build_ir("split_order_after.py", "_split_after_warnings_")

    assert ir["diagnostics"] == []


def test_after_asset_opens_the_shipment_by_identity():
    # A domain event drives the cross-aggregate link. Placing an order raises
    # OrderPlaced. The event handler then issues StartShipment. Shipment's command
    # handler starts a shipment with the order's id.
    namespace, domain = _load("split_order_after.py", "_split_after_run_")

    with domain.domain_context():
        domain.process(
            namespace["PlaceOrder"](order_id="ORD-1", customer_id="CUST-1", total=100.0)
        )

        shipment = domain.repository_for(namespace["Shipment"])._dao.find_by(
            order_id="ORD-1"
        )

    # The split links the two aggregates by the order's id, and the OrderPlaced
    # event drives that link in place of a direct reference.
    assert shipment.order_id == "ORD-1"
    assert shipment.status == "pending"


def test_after_asset_survives_a_redelivered_event():
    # Events are delivered at least once, so a reader who copies this asset gets a
    # redelivered ``OrderPlaced`` at some point. ``order_id`` is ``Shipment``'s
    # own identity. The command handler does nothing for a shipment that is
    # already open, so the asset opens no second shipment for the same order.
    namespace, domain = _load("split_order_after.py", "_split_after_redeliver_")

    with domain.domain_context():
        domain.process(
            namespace["PlaceOrder"](order_id="ORD-1", customer_id="CUST-1", total=100.0)
        )

        # The shipment moves on before the duplicate lands, so a handler that
        # started over would be visible as a reset back to "pending". Look it up
        # by order_id rather than by identity, so this step does not depend on
        # order_id being the identity and the assertions below stay the thing
        # under test.
        repository = domain.repository_for(namespace["Shipment"])
        shipment = repository._dao.find_by(order_id="ORD-1")
        shipment.status = "in_transit"
        repository.add(shipment)

        # Redeliver the same event straight to the handler, the way a restarted
        # subscription would.
        namespace["ShipmentInitiation"]().on_order_placed(
            namespace["OrderPlaced"](
                order_id="ORD-1", customer_id="CUST-1", total=100.0
            )
        )

        shipments = repository._dao.query.filter(order_id="ORD-1").all().items

    assert len(shipments) == 1, (
        "a redelivered OrderPlaced must not open a second shipment"
    )
    assert shipments[0].status == "in_transit", (
        "the handler must leave an open shipment alone, not restart it"
    )
