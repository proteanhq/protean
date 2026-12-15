from protean import Aggregate, Domain
from protean.fields.simple import String
from protean.ir.builder import IRBuilder


class Order(Aggregate):
    customer_name = String(max_length=100, required=True)


class InternalTracker(Aggregate):
    status = String(max_length=20)


class TestInternalElementsExcluded:
    def test_internal_aggregate_excluded_from_elements_index_and_clusters(self):
        domain = Domain(name="InternalTest", root_path=".")
        try:
            domain.register(Order)

            domain.register(InternalTracker, internal=True)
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
