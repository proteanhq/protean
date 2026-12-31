from protean import Aggregate, Domain
from protean.fields import field
from protean.ir.builder import IRBuilder


class Order(Aggregate):
    customer_name: str = field(max_length=100)


class InternalTracker(Aggregate):
    status: str | None = field(max_length=20, default=None)


class TestInternalElementsExcluded:
    def test_internal_aggregate_excluded_from_elements_index_and_clusters(self):
        domain = Domain(name="InternalTest", root_path=".")
        try:
            domain.register(Order)

            domain._register_framework_element(
                InternalTracker, internal=True, auto_generated=False
            )
            domain.init(traverse=False)

            ir = IRBuilder(domain).build()

            agg_fqns = ir["elements"]["AGGREGATE"]
            assert any("Order" in fqn for fqn in agg_fqns)
            assert not any("InternalTracker" in fqn for fqn in agg_fqns)

            cluster_names = [c["aggregate"]["name"] for c in ir["clusters"].values()]
            assert "Order" in cluster_names
            assert "InternalTracker" not in cluster_names
        finally:
            domain.close()
