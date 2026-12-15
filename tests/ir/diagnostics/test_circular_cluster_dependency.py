from protean import Aggregate, Domain, Entity
from protean.fields import Reference
from protean.fields.simple import String
from protean.ir.builder import IRBuilder
from protean.utils import fqn
from tests.ir.diagnostics._helpers import (
    _circular_findings,
)


class Order(Aggregate):
    name = String(max_length=50)
    customer = Reference("Customer")


class Customer(Aggregate):
    name = String(max_length=50)
    latest_order = Reference("Order")


class A(Aggregate):
    name = String(max_length=50)
    b = Reference("B")


class B(Aggregate):
    name = String(max_length=50)
    c = Reference("C")
    d = Reference("D")


class C(Aggregate):
    name = String(max_length=50)
    a = Reference("A")


class D(Aggregate):
    name = String(max_length=50)
    c = Reference("C")


# ``Hub<->LeftSpoke`` and ``Hub<->RightSpoke`` put ``Hub`` on two cycles.
class Hub(Aggregate):
    name = String(max_length=50)
    left = Reference("LeftSpoke")
    right = Reference("RightSpoke")


class LeftSpoke(Aggregate):
    name = String(max_length=50)
    hub = Reference("Hub")


class RightSpoke(Aggregate):
    name = String(max_length=50)
    hub = Reference("Hub")


# ``West<->East`` and ``North<->South`` are two cycles, and ``Bridge`` joins
# them in one direction only.
class West(Aggregate):
    name = String(max_length=50)
    east = Reference("East")


class East(Aggregate):
    name = String(max_length=50)
    west = Reference("West")
    bridge = Reference("Bridge")


class Bridge(Aggregate):
    name = String(max_length=50)
    north = Reference("North")


class North(Aggregate):
    name = String(max_length=50)
    south = Reference("South")


class South(Aggregate):
    name = String(max_length=50)
    north = Reference("North")


# ``OrderInChain->CustomerInRegion->Region`` has no cycle.
class OrderInChain(Aggregate):
    name = String(max_length=50)
    customer = Reference("CustomerInRegion")


class CustomerInRegion(Aggregate):
    name = String(max_length=50)
    region = Reference("Region")


class Region(Aggregate):
    name = String(max_length=50)


class CartItem(Entity, part_of="Cart"):
    sku = String(max_length=50)


class Cart(Aggregate):
    name = String(max_length=50)


class InvoiceLine(Entity, part_of="Invoice"):
    sku = String(max_length=50)
    parent = Reference("Invoice")


class Invoice(Aggregate):
    name = String(max_length=50)


class OrderWithSuppressChecks(
    Aggregate, suppress_checks=["CIRCULAR_CLUSTER_DEPENDENCY"]
):
    name = String(max_length=50)
    customer = Reference("CustomerOfOrderWithSuppressChecks")


class CustomerOfOrderWithSuppressChecks(Aggregate):
    name = String(max_length=50)
    latest_order = Reference("OrderWithSuppressChecks")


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
                name = String(max_length=50)
                b = Reference("B")

            class B(Aggregate, domain=domain):
                name = String(max_length=50)
                c = Reference("C")

            class C(Aggregate, domain=domain):
                name = String(max_length=50)
                a = Reference("A")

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
        """An entity declared with ``part_of`` gets a generated ``Reference`` to its root.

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
