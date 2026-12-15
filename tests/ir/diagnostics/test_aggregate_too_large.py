from protean import Aggregate, Domain, Entity
from protean.fields.simple import Float, String
from protean.ir.builder import IRBuilder


class Order(Aggregate):
    name = String(max_length=100)


class LineItem(Entity, part_of=Order):
    sku = String(max_length=50)


class Discount(Entity, part_of=Order):
    code = String(max_length=20)


class Payment(Entity, part_of=Order):
    amount = Float()


class TestAggregateTooLarge:
    def test_large_aggregate_detected(self):
        domain = Domain(name="LargeAggTest", root_path=".")
        try:
            # The three entities below exceed a limit of 2.
            domain.config["lint"] = {"aggregate_size_limit": 2}

            domain.register(Order)

            domain.register(LineItem)

            domain.register(Discount)

            domain.register(Payment)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            diags = [d for d in ir["diagnostics"] if d["code"] == "AGGREGATE_TOO_LARGE"]
            assert len(diags) == 1
            assert diags[0]["level"] == "info"
            assert "Order" in diags[0]["message"]
            assert "3 entities" in diags[0]["message"]
        finally:
            domain.close()

    def test_no_warning_when_under_limit(self):
        domain = Domain(name="SmallAggTest", root_path=".")
        try:
            domain.register(Order)

            domain.register(LineItem)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            codes = [d["code"] for d in ir["diagnostics"]]
            assert "AGGREGATE_TOO_LARGE" not in codes
        finally:
            domain.close()
