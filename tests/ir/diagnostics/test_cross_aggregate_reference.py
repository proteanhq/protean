from protean import Aggregate, Domain, Entity
from protean.fields import HasMany, HasOne, Reference
from protean.fields.simple import Float, String
from protean.ir.builder import IRBuilder
from protean.utils import fqn
from tests.ir.diagnostics._helpers import (
    _codes_for,
)


class Order(Aggregate):
    total = Float()


class Customer(Aggregate):
    name = String()
    order = Reference(Order)


class Post(Aggregate):
    title = String()
    # The rule ignores a HasMany from the root to its child.
    comments = HasMany("Comment")


class Comment(Entity, part_of=Post):
    content = String()
    post = Reference(Post)


class Basket(Aggregate):
    label = String()
    item = HasOne("BasketItem")
    extras = HasMany("BasketExtra")


class BasketItem(Entity, part_of=Basket):
    sku = String()


class BasketExtra(Entity, part_of=Basket):
    note = String()


class Shelf(Aggregate):
    name = String()


class Catalog(Aggregate):
    name = String()
    products = HasMany("Product")


class Product(Entity, part_of=Catalog):
    sku = String()


class Wishlist(Aggregate):
    product = Reference(Product)


class BaseCustomer(Aggregate, abstract=True):
    name = String()
    order = Reference(Order)


class RetailCustomer(BaseCustomer):
    pass


class CustomerWithSuppressChecks(
    Aggregate, suppress_checks=["CROSS_AGGREGATE_REFERENCE"]
):
    name = String()
    order = Reference(Order)


class Invoice(Aggregate):
    order = Reference(Order)


class TestCrossAggregateReference:
    def test_reference_to_other_aggregate_flagged(self):
        domain = Domain(name="CrossRef", root_path=".")
        try:
            domain.register(Order)

            domain.register(Customer)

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
        finally:
            domain.close()

    def test_child_back_pointer_not_flagged(self):
        domain = Domain(name="PostBlog", root_path=".")
        try:
            domain.register(Post)

            domain.register(Comment)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            codes = [d["code"] for d in ir["diagnostics"]]
            assert "CROSS_AGGREGATE_REFERENCE" not in codes
        finally:
            domain.close()

    def test_associations_only_not_flagged(self):
        domain = Domain(name="OnlyAssoc", root_path=".")
        try:
            domain.register(Basket)

            domain.register(BasketItem)

            domain.register(BasketExtra)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            codes = [d["code"] for d in ir["diagnostics"]]
            assert "CROSS_AGGREGATE_REFERENCE" not in codes
        finally:
            domain.close()

    def test_associations_are_never_flagged_whatever_the_target(self):
        # Protean refuses an association to an aggregate root at init, so the
        # test points the built IR's association targets at another root.
        domain = Domain(name="AssocRetarget", root_path=".")
        try:
            domain.register(Shelf)

            domain.register(Basket)

            domain.register(BasketItem)

            domain.register(BasketExtra)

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
        finally:
            domain.close()

    def test_reference_to_entity_not_flagged(self):
        # The rule flags a Reference only when its target is an aggregate root.
        # Deleting the ``target in cluster_keys`` guard fails this test.
        domain = Domain(name="RefToEntity", root_path=".")
        try:
            domain.register(Catalog)

            domain.register(Product)

            domain.register(Wishlist)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            codes = [d["code"] for d in ir["diagnostics"]]
            assert "CROSS_AGGREGATE_REFERENCE" not in codes
        finally:
            domain.close()

    def test_a_reference_from_an_abstract_base_is_flagged_on_its_subclass(self):
        domain = Domain(name="CrossRefAbstract", root_path=".")
        try:
            domain.register(Order)

            domain.register(RetailCustomer)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            flagged = [
                (d["element"], d["field"])
                for d in ir["diagnostics"]
                if d["code"] == "CROSS_AGGREGATE_REFERENCE"
            ]
            assert flagged == [(fqn(RetailCustomer), "order")]
        finally:
            domain.close()

    def test_suppress_checks_drops_code(self):
        domain = Domain(name="CrossRefSuppress", root_path=".")
        try:
            domain.register(Order)

            domain.register(CustomerWithSuppressChecks)

            domain.register(Invoice)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            # Invoice has the same shape and is still flagged, so the suppression
            # covers Customer only.
            assert "CROSS_AGGREGATE_REFERENCE" not in _codes_for(ir, "Customer")
            assert "CROSS_AGGREGATE_REFERENCE" in _codes_for(ir, "Invoice")
        finally:
            domain.close()
