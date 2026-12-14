from protean import Domain
from protean.fields import HasMany, HasOne, Reference
from protean.fields.simple import Float, String
from protean.ir.builder import IRBuilder
from protean.utils import fqn
from tests.ir.diagnostics._helpers import (
    _codes_for,
)


class TestCrossAggregateReference:
    def test_reference_to_other_aggregate_flagged(self):
        domain = Domain(name="CrossRef", root_path=".")

        @domain.aggregate
        class Order:
            total = Float()

        @domain.aggregate
        class Customer:
            name = String()
            order = Reference(Order)

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        diags = [
            d for d in ir["diagnostics"] if d["code"] == "CROSS_AGGREGATE_REFERENCE"
        ]
        assert len(diags) == 1
        d = diags[0]
        assert d["element"] == fqn(Customer)
        assert d["field"] == "order"
        assert d["level"] == "warning"
        assert d["category"] == "aggregate_design"
        assert d["rule"]["rationale"]
        assert d["rule"]["fix"]
        assert d["suggestion"] == d["rule"]["fix"]

    def test_child_back_pointer_not_flagged(self):
        domain = Domain(name="PostBlog", root_path=".")

        @domain.aggregate
        class Post:
            title = String()
            # The rule ignores a HasMany from the root to its child.
            comments = HasMany("Comment")

        @domain.entity(part_of=Post)
        class Comment:
            content = String()
            post = Reference(Post)

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        codes = [d["code"] for d in ir["diagnostics"]]
        assert "CROSS_AGGREGATE_REFERENCE" not in codes

    def test_associations_only_not_flagged(self):
        domain = Domain(name="OnlyAssoc", root_path=".")

        @domain.aggregate
        class Basket:
            label = String()
            item = HasOne("BasketItem")
            extras = HasMany("BasketExtra")

        @domain.entity(part_of=Basket)
        class BasketItem:
            sku = String()

        @domain.entity(part_of=Basket)
        class BasketExtra:
            note = String()

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        codes = [d["code"] for d in ir["diagnostics"]]
        assert "CROSS_AGGREGATE_REFERENCE" not in codes

    def test_associations_are_never_flagged_whatever_the_target(self):
        # Protean refuses an association to an aggregate root at init, so the
        # test points the built IR's association targets at another root.
        domain = Domain(name="AssocRetarget", root_path=".")

        @domain.aggregate
        class Shelf:
            name = String()

        @domain.aggregate
        class Basket:
            label = String()
            item = HasOne("BasketItem")
            extras = HasMany("BasketExtra")

        @domain.entity(part_of=Basket)
        class BasketItem:
            sku = String()

        @domain.entity(part_of=Basket)
        class BasketExtra:
            note = String()

        domain.init(traverse=False)
        builder = IRBuilder(domain)
        ir = builder.build()

        fields = ir["clusters"][fqn(Basket)]["aggregate"]["fields"]
        fields["item"]["target"] = fqn(Shelf)
        fields["extras"]["target"] = fqn(Shelf)

        builder._diagnostics = []
        builder._diagnose_cross_aggregate_reference(ir)

        codes = [d["code"] for d in builder._diagnostics]
        assert "CROSS_AGGREGATE_REFERENCE" not in codes

    def test_reference_to_entity_not_flagged(self):
        # The rule flags a Reference only when its target is an aggregate root.
        # Deleting the ``target in cluster_keys`` guard fails this test.
        domain = Domain(name="RefToEntity", root_path=".")

        @domain.aggregate
        class Catalog:
            name = String()
            products = HasMany("Product")

        @domain.entity(part_of=Catalog)
        class Product:
            sku = String()

        @domain.aggregate
        class Wishlist:
            product = Reference(Product)

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        codes = [d["code"] for d in ir["diagnostics"]]
        assert "CROSS_AGGREGATE_REFERENCE" not in codes

    def test_abstract_aggregate_not_flagged(self):
        # Nothing instantiates an abstract aggregate, so the rule skips it.
        domain = Domain(name="CrossRefAbstract", root_path=".")

        @domain.aggregate
        class Order:
            total = Float()

        @domain.aggregate(abstract=True)
        class BaseCustomer:
            name = String()
            order = Reference(Order)

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        codes = [d["code"] for d in ir["diagnostics"]]
        assert "CROSS_AGGREGATE_REFERENCE" not in codes

    def test_suppress_checks_drops_code(self):
        domain = Domain(name="CrossRefSuppress", root_path=".")

        @domain.aggregate
        class Order:
            total = Float()

        @domain.aggregate(suppress_checks=["CROSS_AGGREGATE_REFERENCE"])
        class Customer:
            name = String()
            order = Reference(Order)

        @domain.aggregate
        class Invoice:
            order = Reference(Order)

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        # Invoice has the same shape and is still flagged, so the suppression
        # covers Customer only.
        assert "CROSS_AGGREGATE_REFERENCE" not in _codes_for(ir, "Customer")
        assert "CROSS_AGGREGATE_REFERENCE" in _codes_for(ir, "Invoice")
