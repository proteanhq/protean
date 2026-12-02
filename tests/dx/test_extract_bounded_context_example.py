"""The extract-bounded-context skill's after asset fixes the diagnostic its before asset reports.

``test_examples.py`` only inits each asset. These tests build each asset's IR
the way ``check`` does.

The before asset is one ``Domain`` whose ``Order`` and ``Shipment`` clusters
reference each other. ``check`` also reports ``CROSS_AGGREGATE_REFERENCE`` on
its cross-cluster ``Reference``. The skill names that code as a second problem,
so the before test asserts only ``CIRCULAR_CLUSTER_DEPENDENCY``. The after asset splits the
clusters into two ``Domain`` objects that talk by a published event.

Both after domains run in one process. Each one configures its own ``inline``
broker object, so the after asset relays the event by hand. The hand relay
is the only part of the example that a deployed system does differently: it
dispatches through the ``OutboxProcessor``. The flow test runs
Protean's external ``OutboxProcessor`` over the same outbox row. The hand relay
has to publish the same stream and envelope.

Each asset runs under its own ``run_name``, because both assets define
same-named events and aggregates. The runner mirrors ``test_examples.py`` and
``test_saga_flow_example.py``.
"""

from __future__ import annotations

import asyncio
import runpy
from pathlib import Path

import pytest

from protean import dx
from protean.domain import Domain
from protean.ir.builder import IRBuilder
from protean.server.engine import Engine
from protean.utils.eventing import Message

# The tests build their domains from package data, so they skip the autouse
# ``test_domain`` fixture and its setup cost.
pytestmark = pytest.mark.no_test_domain

PACK_ROOT = Path(str(dx.pack_files()))
ASSETS_DIR = PACK_ROOT / dx.SKILLS_DIR / "extract-bounded-context" / "assets"

CIRCULAR = "CIRCULAR_CLUSTER_DEPENDENCY"
CROSS_REFERENCE = "CROSS_AGGREGATE_REFERENCE"

# The runner executes an asset by path, so it needs the pack unpacked on disk.
# ``dx.pack_files()`` does not promise a filesystem root, and a zip install has
# none. CI installs unzipped, so the skip fires only in the zip case.
if not PACK_ROOT.is_dir():
    pytest.skip(
        "DX pack is not unpacked on disk; the extract-bounded-context assets are "
        "executed by path",
        allow_module_level=True,
    )


def _run_asset(asset_name: str, run_name: str) -> dict:
    return runpy.run_path(str(ASSETS_DIR / asset_name), run_name=run_name)


def _domains(asset_name: str, run_name: str) -> list[Domain]:
    """Run one asset and return the initialized domains it defines, in order."""
    namespace = _run_asset(asset_name, run_name)
    domains = [value for value in namespace.values() if isinstance(value, Domain)]
    for domain in domains:
        domain.init(traverse=False)
    return domains


def _findings(ir: dict, code: str) -> list[dict]:
    return [d for d in ir["diagnostics"] if d["code"] == code]


def _record_publishes(broker, sink: list) -> None:
    original = broker.publish

    def publish(stream, message):
        sink.append((stream, message))
        return original(stream, message)

    broker.publish = publish


def _dispatch_externally(domain: Domain) -> list[tuple]:
    sent: list[tuple] = []
    _record_publishes(domain.brokers["events"], sent)

    with domain.domain_context():
        engine = Engine(domain)
        loop = asyncio.new_event_loop()
        try:
            for processor in engine._outbox_processors.values():
                loop.run_until_complete(processor.initialize())
            for processor in engine._outbox_processors.values():
                if processor.is_external:
                    loop.run_until_complete(processor.tick())
        finally:
            loop.close()
    return sent


def _capture_relay(domain: Domain, relay) -> list[tuple]:
    """Return what the asset's hand relay publishes on the consumer's broker."""
    sent: list[tuple] = []
    _record_publishes(domain.brokers["events"], sent)
    relay()
    return sent


def test_before_asset_reports_circular_cluster_dependency():
    domains = _domains("extract_bounded_context_before.py", "_ebc_before_")
    assert len(domains) == 1, "the before asset is one Domain holding both contexts"
    ir = IRBuilder(domains[0]).build()

    findings = _findings(ir, CIRCULAR)
    elements = sorted(d["element"] for d in findings)
    # Both FQNs carry the run_name prefix, so a cluster from an after run
    # cannot satisfy this.
    assert elements == ["_ebc_before_.Order", "_ebc_before_.Shipment"]
    for finding in findings:
        assert finding["level"] == "warning"


def test_after_asset_clears_the_targeted_codes_on_both_domains():
    domains = _domains("extract_bounded_context_after.py", "_ebc_after_")
    assert len(domains) == 2, "the after asset splits the context into two Domains"

    for domain in domains:
        ir = IRBuilder(domain).build()
        assert _findings(ir, CIRCULAR) == [], (
            f"{domain.name} must not report {CIRCULAR}; the extraction removed the "
            "cross-context references that formed the cycle"
        )
        assert _findings(ir, CROSS_REFERENCE) == [], (
            f"{domain.name} must not report {CROSS_REFERENCE}; the seam now crosses "
            "by identity (order_id), with no Reference into the other context"
        )


def test_after_flow_creates_a_shipment_from_the_sales_event():
    # Each after domain has one aggregate, so neither code can fire there.
    # test_after_asset_clears_the_targeted_codes_on_both_domains therefore
    # cannot fail on a broken extraction. This test runs the
    # subscriber and the event wiring the skill teaches, through the asset's
    # own relay.
    namespace = _run_asset("extract_bounded_context_after.py", "_ebc_flow_")
    sales = namespace["sales"]
    fulfilment = namespace["fulfilment"]
    Order = namespace["Order"]
    PlaceOrder = namespace["PlaceOrder"]
    Shipment = namespace["Shipment"]
    OrderPlaced = namespace["OrderPlaced"]
    relay_last_order_event = namespace["relay_last_order_event"]
    sales.init(traverse=False)
    fulfilment.init(traverse=False)

    assert sales.has_outbox, (
        "the sales domain must have the outbox on, or a deployed domain would "
        "dispatch nothing and the subscriber would never hear the event"
    )

    # Broker names are local to a Domain, so both sides must declare the broker
    # the event crosses on. If only sales had "events", a deployed sales domain
    # would dispatch there while fulfilment listened on its own "default", and
    # the two would never meet.
    assert "events" in sales.brokers
    assert "events" in fulfilment.brokers, (
        "fulfilment must declare the shared 'events' broker; a Domain does not "
        "inherit another Domain's broker registry"
    )

    # The consumer names the message type as a string instead of importing the
    # producer's class, so the test pins that string to the type sales emits.
    assert namespace["SALES_ORDER_PLACED"] == OrderPlaced.__type__

    with sales.domain_context():
        sales.process(PlaceOrder(customer_id="CUST-1", address="1 Market St"))
        fact = sales.event_store.read(Order.meta_.stream_category)[-1]

    assert fact.data["customer_id"] == "CUST-1", "sales must record OrderPlaced"
    order_id = fact.data["order_id"]

    # The subscriber is written against this category and this envelope.
    external = fact.to_external_dict()
    assert fact.metadata.domain.stream_category == "sales::order"
    assert set(external) == {"data", "metadata"}
    assert external["data"]["order_id"] == order_id

    # `has_outbox` alone does not prove that the event reaches an external
    # outbox row. `_outbox_repos` is private. It is the only way to see the rows
    # without running the server. The asset does not use it.
    #
    # Every event gets an internal row targeting "default" whether or not it is
    # published, so a match on type alone would pass with nothing bound for
    # external dispatch. "events" is the broker named in
    # `outbox.external_brokers`, so a row targeting it is the external
    # publication.
    with sales.domain_context():
        rows = sales._outbox_repos["default"]._dao.query.all().items
    published = [
        row
        for row in rows
        if row.type == OrderPlaced.__type__ and row.target_broker == "events"
    ]
    assert published, (
        "the published OrderPlaced must reach an outbox row targeting the "
        "external 'events' broker; without one a deployed OutboxProcessor has "
        "nothing to dispatch to fulfilment"
    )
    row = published[-1]
    assert row.metadata_.domain.stream_category == "sales::order"
    assert Message(data=row.data, metadata=row.metadata_).to_external_dict() == external

    # Without shared infrastructure, the closest check to a deployment runs
    # Protean's external `OutboxProcessor` over that row. A change in how
    # Protean dispatches externally then fails this test.
    dispatched = _dispatch_externally(sales)
    assert dispatched, "the external OutboxProcessor must publish the outbox row"
    assert dispatched == [("sales::order", external)], (
        "the subscriber is written against this stream and envelope, so the real "
        "processor must be the thing that produces them"
    )

    # A hand relay that differs from the processor would let the one-process
    # demo pass. A deployed pair of domains would still fail.
    relayed = _capture_relay(fulfilment, relay_last_order_event)
    assert relayed == dispatched, (
        "the asset's stand-in relay must publish what the real OutboxProcessor "
        "publishes, or the demo proves nothing about the deployed path"
    )

    with fulfilment.domain_context():
        shipments = fulfilment.repository_for(Shipment).query.all()

    assert shipments.total == 1, (
        "fulfilment must open exactly one shipment from the sales event; the "
        "subscriber translates OrderPlaced into a CreateShipment command"
    )
    shipment = shipments.items[0]
    assert shipment.order_id == order_id, "the shipment holds the order by identity"
    assert shipment.address == "1 Market St"
    assert shipment.status == "pending"
