from typing import Annotated

import pytest

from protean import Aggregate, Domain, Entity, ValueObject
from protean.fields import auto, field
from protean.fields.association import _Reference
from protean.ir.builder import IRBuilder
from protean.utils import fqn
from tests.ir.diagnostics._helpers import (
    _circular_findings,
)

# Each key type names the one aggregate it identifies, so a field of the type is a
# link to the cluster of that aggregate.
type OrderKey = str
type CustomerKey = str
type AKey = str
type BKey = str
type CKey = str
type DKey = str
type HubKey = str
type LeftSpokeKey = str
type RightSpokeKey = str
type WestKey = str
type EastKey = str
type BridgeKey = str
type NorthKey = str
type SouthKey = str
type ChainOrderKey = str
type ChainCustomerKey = str
type RegionKey = str
type SuppressedOrderKey = str
type UnsuppressedCustomerKey = str


class Order(Aggregate):
    id: OrderKey = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)
    customer_id: CustomerKey | None = None


class Customer(Aggregate):
    id: CustomerKey = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)
    latest_order_id: OrderKey | None = None


class A(Aggregate):
    id: AKey = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)
    b_id: BKey | None = None


class B(Aggregate):
    id: BKey = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)
    c_id: CKey | None = None
    d_id: DKey | None = None


class C(Aggregate):
    id: CKey = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)
    a_id: AKey | None = None


class D(Aggregate):
    id: DKey = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)
    c_id: CKey | None = None


# ``Hub<->LeftSpoke`` and ``Hub<->RightSpoke`` put ``Hub`` on two cycles.
class Hub(Aggregate):
    id: HubKey = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)
    left_id: LeftSpokeKey | None = None
    right_id: RightSpokeKey | None = None


class LeftSpoke(Aggregate):
    id: LeftSpokeKey = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)
    hub_id: HubKey | None = None


class RightSpoke(Aggregate):
    id: RightSpokeKey = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)
    hub_id: HubKey | None = None


# ``West<->East`` and ``North<->South`` are two cycles, and ``Bridge`` joins
# them in one direction only.
class West(Aggregate):
    id: WestKey = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)
    east_id: EastKey | None = None


class East(Aggregate):
    id: EastKey = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)
    west_id: WestKey | None = None
    bridge_id: BridgeKey | None = None


class Bridge(Aggregate):
    id: BridgeKey = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)
    north_id: NorthKey | None = None


class North(Aggregate):
    id: NorthKey = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)
    south_id: SouthKey | None = None


class South(Aggregate):
    id: SouthKey = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)
    north_id: NorthKey | None = None


# ``OrderInChain->CustomerInRegion->Region`` has no cycle.
class OrderInChain(Aggregate):
    id: ChainOrderKey = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)
    customer_id: ChainCustomerKey | None = None


class CustomerInRegion(Aggregate):
    id: ChainCustomerKey = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)
    region_id: RegionKey | None = None


class Region(Aggregate):
    id: RegionKey = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)


class CartItem(Entity, part_of="Cart"):
    sku: str | None = field(max_length=50, default=None)


class Cart(Aggregate):
    name: str | None = field(max_length=50, default=None)


class InvoiceLine(Entity, part_of="Invoice"):
    sku: str | None = field(max_length=50, default=None)
    parent = _Reference("Invoice")


class Invoice(Aggregate):
    name: str | None = field(max_length=50, default=None)


class OrderWithSuppressChecks(
    Aggregate, suppress_checks=["CIRCULAR_CLUSTER_DEPENDENCY"]
):
    id: SuppressedOrderKey = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)
    customer_id: UnsuppressedCustomerKey | None = None


class CustomerOfOrderWithSuppressChecks(Aggregate):
    id: UnsuppressedCustomerKey = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)
    latest_order_id: SuppressedOrderKey | None = None


class TestCircularClusterDependency:
    def test_two_cluster_cycle_flags_both(self):
        domain = Domain(name="TwoCycle", root_path=".")
        try:
            domain.register(Order)
            domain.register(Customer)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            findings = _circular_findings(ir)
            assert len(findings) == 2, "one diagnostic per participating cluster"
            assert sorted(d["element"] for d in findings) == sorted(
                [fqn(Order), fqn(Customer)]
            )
            for d in findings:
                assert d["level"] == "warning"
                assert d["category"] == "bounded_context"
                assert fqn(Order) in d["message"]
                assert fqn(Customer) in d["message"]
                assert d["element"] in d["message"]
        finally:
            domain.close()

    def test_three_cluster_cycle_is_deterministic(self):
        def build() -> dict:
            domain = Domain(name="ThreeCycle", root_path=".")

            class A(Aggregate, domain=domain):
                id: AKey = auto(identifier=True)
                name: str | None = field(max_length=50, default=None)
                b_id: BKey | None = None

            class B(Aggregate, domain=domain):
                id: BKey = auto(identifier=True)
                name: str | None = field(max_length=50, default=None)
                c_id: CKey | None = None

            class C(Aggregate, domain=domain):
                id: CKey = auto(identifier=True)
                name: str | None = field(max_length=50, default=None)
                a_id: AKey | None = None

            domain.init(traverse=False)
            return IRBuilder(domain).build()

        first = _circular_findings(build())
        assert len(first) == 3, "one diagnostic per cluster in the 3-cycle"
        second = _circular_findings(build())
        assert [d["message"] for d in first] == [d["message"] for d in second]

    def test_node_reachable_only_through_finalized_node_is_flagged(self):
        # ``D->C->A->B->D`` is a cycle through ``D``, so all four clusters form one
        # strongly connected component. A plain depth-first search finishes ``C``
        # before it reaches ``D``. If it detects cycles only at neighbours on its
        # stack, it misses ``D``.
        domain = Domain(name="SccReach", root_path=".")
        try:
            domain.register(A)
            domain.register(B)
            domain.register(C)
            domain.register(D)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            findings = _circular_findings(ir)
            elements = [d["element"] for d in findings]
            assert sorted(elements) == sorted([fqn(A), fqn(B), fqn(C), fqn(D)])
            assert len(elements) == len(set(elements))
        finally:
            domain.close()

    def test_cluster_on_two_cycles_is_reported_once(self):
        # A rule that kept one frozenset per cycle would report ``Hub`` twice.
        domain = Domain(name="FigureEight", root_path=".")
        try:
            domain.register(Hub)
            domain.register(LeftSpoke)
            domain.register(RightSpoke)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            elements = [d["element"] for d in _circular_findings(ir)]
            assert sorted(elements) == sorted(
                [fqn(Hub), fqn(LeftSpoke), fqn(RightSpoke)]
            )
            assert elements.count(fqn(Hub)) == 1, "cluster on two cycles reported once"
        finally:
            domain.close()

    def test_two_disjoint_cycles_do_not_bleed(self):
        domain = Domain(name="TwoDisjoint", root_path=".")
        try:
            domain.register(West)
            domain.register(East)
            domain.register(Bridge)
            domain.register(North)
            domain.register(South)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            elements = [d["element"] for d in _circular_findings(ir)]
            assert sorted(elements) == sorted(
                [fqn(West), fqn(East), fqn(North), fqn(South)]
            )
            assert fqn(Bridge) not in elements, "acyclic bridge is not part of a cycle"
        finally:
            domain.close()

    def test_acyclic_chain_is_not_flagged(self):
        domain = Domain(name="Acyclic", root_path=".")
        try:
            domain.register(OrderInChain)
            domain.register(CustomerInRegion)
            domain.register(Region)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert _circular_findings(ir) == []
        finally:
            domain.close()

    def test_auto_generated_back_pointer_is_not_an_edge(self):
        """An entity declared with ``part_of`` gets a generated ``_Reference`` to its root.

        That reference targets the entity's own cluster FQN. The guard
        ``target != cluster_fqn`` must drop it, so no self-loop cycle is
        reported.
        """
        domain = Domain(name="BackPointer", root_path=".")
        try:
            domain.register(CartItem)
            domain.register(Cart)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert _circular_findings(ir) == []
        finally:
            domain.close()

    def test_intra_cluster_explicit_reference_is_not_an_edge(self):
        """The entity shares its root's FQN as its cluster, so its explicit ``Reference`` to the root stays inside one cluster."""
        domain = Domain(name="IntraRef", root_path=".")
        try:
            domain.register(InvoiceLine)
            domain.register(Invoice)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert _circular_findings(ir) == []
        finally:
            domain.close()

    def test_per_element_suppression_removes_only_that_cluster(self):
        domain = Domain(name="CycleSuppress", root_path=".")
        try:
            domain.register(OrderWithSuppressChecks)
            domain.register(CustomerOfOrderWithSuppressChecks)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            elements = [d["element"] for d in _circular_findings(ir)]
            assert fqn(OrderWithSuppressChecks) not in elements, (
                "suppressed cluster is gone"
            )
            assert elements == [fqn(CustomerOfOrderWithSuppressChecks)], (
                "the other cluster survives"
            )
        finally:
            domain.close()


type OrderId = str
type ShipmentId = str
type CarrierId = str
type ShipmentRef = Annotated[ShipmentId, field(max_length=36)]
type ShipmentIds = list[ShipmentId]

# An assignment gives ``str`` a second name, and the IR sees only ``str``.
PlainOrderId = str
PlainShipmentId = str


class Shipment(Aggregate):
    shipment_id: ShipmentId = auto(identifier=True)
    order_id: OrderId


class OrderWithShipment(Aggregate):
    order_id: OrderId = auto(identifier=True)
    shipment_id: ShipmentId | None = None


class OrderWithShipmentList(Aggregate):
    order_id: OrderId = auto(identifier=True)
    shipment_ids: list[ShipmentId] = field(default_factory=list)


class OrderWithSharedListType(Aggregate):
    order_id: OrderId = auto(identifier=True)
    shipment_ids: ShipmentIds = field(default_factory=list)


class OrderWithShipmentRef(Aggregate):
    order_id: OrderId = auto(identifier=True)
    shipment: ShipmentRef | None = None


class OrderWithParcels(Aggregate):
    order_id: OrderId = auto(identifier=True)


class Parcel(Entity, part_of=OrderWithParcels):
    shipment_id: ShipmentId


class Delivery(ValueObject):
    shipment_id: ShipmentId


type SharedDelivery = Delivery


class OrderWithDelivery(Aggregate):
    order_id: OrderId = auto(identifier=True)
    delivery: Delivery | None = None


class OrderWithDeliveryList(Aggregate):
    order_id: OrderId = auto(identifier=True)
    deliveries: list[Delivery] = field(default_factory=list)


class OrderWithSharedDelivery(Aggregate):
    order_id: OrderId = auto(identifier=True)
    delivery: SharedDelivery


class DeliveryPlan(ValueObject):
    delivery: Delivery


class OrderWithDeliveryPlan(Aggregate):
    order_id: OrderId = auto(identifier=True)
    plan: DeliveryPlan


class ReturnWithDelivery(Aggregate):
    return_id: OrderId = auto(identifier=True)
    delivery: Delivery


class AbstractOrder(Aggregate, abstract=True):
    note: str | None = None


class Dispatch(ValueObject, part_of=AbstractOrder):
    shipment_id: ShipmentId


class OrderFromAbstract(AbstractOrder):
    order_id: OrderId = auto(identifier=True)
    dispatch: Dispatch


class OrderWithoutLinks(Aggregate):
    order_id: OrderId = auto(identifier=True)


class PaymentWithoutLinks(Aggregate):
    order_id: OrderId = auto(identifier=True)


class OrderWithParent(Aggregate):
    order_id: OrderId = auto(identifier=True)
    parent_order_id: OrderId | None = None


class PaymentWithParent(Aggregate):
    order_id: OrderId = auto(identifier=True)
    refunded_order_id: OrderId | None = None


class ShipmentWithReference(Aggregate):
    shipment_id: ShipmentId = auto(identifier=True)
    order = _Reference(OrderWithShipment)


class OrderWithReference(Aggregate):
    name: str | None = None
    customer = _Reference("CustomerWithReference")


class CustomerWithReference(Aggregate):
    name: str | None = None
    latest_order = _Reference("OrderWithReference")


class ShipmentWithCarrier(Aggregate):
    shipment_id: ShipmentId = auto(identifier=True)
    carrier_id: CarrierId


class CarrierWithOrder(Aggregate):
    carrier_id: CarrierId = auto(identifier=True)
    order_id: OrderId


class Carrier(Aggregate):
    carrier_id: CarrierId = auto(identifier=True)


class OrderWithBareStr(Aggregate):
    order_id: str = auto(identifier=True)
    shipment_id: str | None = None


class ShipmentWithBareStr(Aggregate):
    shipment_id: str = auto(identifier=True)
    order_id: str


class OrderWithPlainAlias(Aggregate):
    order_id: PlainOrderId = auto(identifier=True)
    shipment_id: PlainShipmentId | None = None


class ShipmentWithPlainAlias(Aggregate):
    shipment_id: PlainShipmentId = auto(identifier=True)
    order_id: PlainOrderId


class OrderKeyedByAutoFunction(Aggregate):
    order_id: str = auto(identifier=True)
    shipment_id: ShipmentId | None = None


class OrderKeyedByIdentifierFunction(Aggregate):
    order_id: str = auto(identifier=True)
    shipment_id: ShipmentId | None = None


class OrderWithIdentifierFunctionLink(Aggregate):
    order_id: OrderId = auto(identifier=True)
    shipment_id: str | None = None


class OrderKeyedByField(Aggregate):
    order_id: OrderId = field(identifier=True, max_length=36)
    shipment_id: ShipmentId | None = None


class OrderWithShipmentSet(Aggregate):
    order_id: OrderId = auto(identifier=True)
    shipment_ids: set[ShipmentId] = field(default_factory=set)


class OrderWithShipmentDict(Aggregate):
    order_id: OrderId = auto(identifier=True)
    shipments: dict[str, ShipmentId] = field(default_factory=dict)


class Route(ValueObject):
    shipment_id: ShipmentId
    detour: "Route | None" = None


class OrderWithRoute(Aggregate):
    order_id: OrderId = auto(identifier=True)
    route: Route


class ShipmentWithSuppressChecks(
    Aggregate, suppress_checks=["CIRCULAR_CLUSTER_DEPENDENCY"]
):
    shipment_id: ShipmentId = auto(identifier=True)
    order_id: OrderId


def _build(*classes: type) -> dict:
    domain = Domain(name="SharedTypes", root_path=".")
    try:
        for cls in classes:
            domain.register(cls)
        domain.init(traverse=False)
        return IRBuilder(domain).build()
    finally:
        domain.close()


def _flagged(*classes: type) -> list[str]:
    return [d["element"] for d in _circular_findings(_build(*classes))]


class TestSharedIdentityTypes:
    @pytest.mark.parametrize(
        ("order", "others"),
        [
            pytest.param(OrderWithShipment, [], id="optional"),
            pytest.param(OrderWithShipmentList, [], id="list"),
            pytest.param(OrderWithShipmentSet, [], id="set"),
            pytest.param(OrderWithShipmentDict, [], id="dict"),
            pytest.param(OrderKeyedByField, [], id="keyed-by-field"),
            pytest.param(OrderWithSharedListType, [], id="shared-list-type"),
            pytest.param(OrderWithShipmentRef, [], id="built-from-another"),
            pytest.param(OrderWithParcels, [Parcel], id="child-entity"),
            pytest.param(OrderWithDelivery, [Delivery], id="value-object"),
            pytest.param(OrderWithDeliveryList, [Delivery], id="value-object-list"),
            pytest.param(OrderWithSharedDelivery, [Delivery], id="shared-value-object"),
            pytest.param(
                OrderWithDeliveryPlan,
                [Delivery, DeliveryPlan],
                id="nested-value-object",
            ),
            pytest.param(OrderWithRoute, [Route], id="self-holding-value-object"),
        ],
    )
    def test_cycle_flags_both_clusters(self, order, others):
        findings = _circular_findings(_build(order, *others, Shipment))

        assert [d["element"] for d in findings] == sorted([fqn(order), fqn(Shipment)])
        for d in findings:
            assert fqn(order) in d["message"]
            assert fqn(Shipment) in d["message"]

    def test_every_cluster_that_embeds_a_value_object_gets_its_edges(self):
        """The IR lists the value object in one of the two clusters that embed it."""
        ir = _build(OrderWithDelivery, ReturnWithDelivery, Delivery, Shipment)

        holders = [
            name
            for name, cluster in ir["clusters"].items()
            if fqn(Delivery) in cluster["value_objects"]
        ]
        assert len(holders) == 1
        assert [d["element"] for d in _circular_findings(ir)] == sorted(
            [fqn(OrderWithDelivery), fqn(ReturnWithDelivery), fqn(Shipment)]
        )

    def test_value_object_outside_every_cluster_gives_its_edges(self):
        ir = _build(OrderFromAbstract, Dispatch, Shipment)

        assert fqn(Dispatch) in ir["value_objects"]
        assert [d["element"] for d in _circular_findings(ir)] == sorted(
            [fqn(OrderFromAbstract), fqn(Shipment)]
        )

    def test_shared_type_one_way_and_reference_the_other(self):
        assert _flagged(OrderWithShipment, ShipmentWithReference) == sorted(
            [fqn(OrderWithShipment), fqn(ShipmentWithReference)]
        )

    def test_three_cluster_cycle_flags_all(self):
        cycle = [OrderWithShipment, ShipmentWithCarrier, CarrierWithOrder]

        assert _flagged(*cycle) == sorted(fqn(cls) for cls in cycle)

    def test_links_between_aggregates_that_share_a_key_type(self):
        assert _flagged(OrderWithParent, PaymentWithParent) == sorted(
            [fqn(OrderWithParent), fqn(PaymentWithParent)]
        )

    @pytest.mark.parametrize(
        "classes",
        [
            pytest.param([OrderWithoutLinks, PaymentWithoutLinks], id="shared-key"),
            pytest.param([OrderWithoutLinks, Shipment], id="one-way"),
            pytest.param(
                [OrderWithShipment, ShipmentWithCarrier, Carrier], id="acyclic-chain"
            ),
            pytest.param([OrderWithBareStr, ShipmentWithBareStr], id="bare-str"),
            pytest.param(
                [OrderWithPlainAlias, ShipmentWithPlainAlias], id="plain-alias"
            ),
            pytest.param(
                [OrderWithRoute, Route, ShipmentWithCarrier, Carrier],
                id="self-holding-value-object",
            ),
            pytest.param([OrderKeyedByAutoFunction, Shipment], id="auto-function-key"),
            pytest.param(
                [OrderKeyedByIdentifierFunction, Shipment],
                id="identifier-function-key",
            ),
            pytest.param(
                [OrderWithIdentifierFunctionLink, Shipment],
                id="identifier-function-link",
            ),
        ],
    )
    def test_no_cycle_is_not_flagged(self, classes):
        ir = _build(*classes)

        assert len(ir["clusters"]) >= 2
        assert _circular_findings(ir) == []

    def test_field_of_the_clusters_own_identity_type_adds_no_edge(self):
        ir = _build(OrderWithParent)

        order = fqn(OrderWithParent)
        # The type targets its own cluster, so only the self-edge rule drops it.
        assert [t["targets"] for t in ir["shared_types"].values()] == [[order]]
        assert _circular_findings(ir) == []
        assert IRBuilder._cluster_adjacency(ir["clusters"], ir["shared_types"], {}) == {
            order: []
        }

    def test_message_and_order_match_a_reference_cycle(self):
        def messages(first: type, second: type) -> list[str]:
            return [
                d["message"]
                .replace(fqn(first), "<first>")
                .replace(fqn(second), "<second>")
                for d in _circular_findings(_build(first, second))
            ]

        # ``CustomerWithReference`` sorts before ``OrderWithReference``, as ``OrderWithShipment`` does
        # before ``Shipment``.
        shared = messages(OrderWithShipment, Shipment)
        assert len(shared) == 2
        assert shared == messages(CustomerWithReference, OrderWithReference)

    def test_per_element_suppression_removes_only_that_cluster(self):
        assert _flagged(OrderWithShipment, ShipmentWithSuppressChecks) == [
            fqn(OrderWithShipment)
        ]
