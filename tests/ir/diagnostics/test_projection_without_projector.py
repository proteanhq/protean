from protean import Aggregate, Domain, Event, Projection, Projector, handle
from protean.fields import auto, field
from protean.ir.builder import IRBuilder


class Order(Aggregate):
    name: str | None = field(max_length=100, default=None)


class OrderPlaced(Event, part_of=Order):
    name: str


class OrderView(Projection):
    order_id: str = auto(identifier=True)
    name: str | None = field(max_length=100, default=None)


class OrderProjector(Projector, projector_for=OrderView, aggregates=[Order]):
    @handle(OrderPlaced)
    def on_placed(self, event):
        pass


class VerifiedPurchases(Projection, externally_populated=True):
    order_id: str = auto(identifier=True)
    name: str | None = field(max_length=100, default=None)


class PlainView(Projection):
    order_id: str = auto(identifier=True)
    name: str | None = field(max_length=100, default=None)


class TestProjectionWithoutProjector:
    def test_no_warning_when_projector_exists(self):
        domain = Domain(name="WithProjTest", root_path=".")
        try:
            domain.register(Order)

            domain.register(OrderPlaced)

            domain.register(OrderView)

            domain.register(OrderProjector)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            codes = [d["code"] for d in ir["diagnostics"]]
            assert "PROJECTION_WITHOUT_PROJECTOR" not in codes
        finally:
            domain.close()

    def test_no_warning_when_externally_populated(self):
        """A subscriber or handler writes an ``externally_populated`` projection, as in the ACL pattern."""
        domain = Domain(name="AclProjTest", root_path=".")
        try:
            domain.register(Order)

            domain.register(VerifiedPurchases)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            proj_warnings = [
                d
                for d in ir["diagnostics"]
                if d["code"] == "PROJECTION_WITHOUT_PROJECTOR"
                and "VerifiedPurchases" in d["element"]
            ]
            assert proj_warnings == []
        finally:
            domain.close()

    def test_projection_without_projector_warns_once(self):
        """The opt-out is explicit, so this test also fails if ``externally_populated`` defaults to on."""
        domain = Domain(name="PlainProjTest", root_path=".")
        try:
            domain.register(Order)

            domain.register(PlainView)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            proj_warnings = [
                d
                for d in ir["diagnostics"]
                if d["code"] == "PROJECTION_WITHOUT_PROJECTOR"
                and "PlainView" in d["element"]
            ]
            assert len(proj_warnings) == 1
            diag = proj_warnings[0]
            assert diag["level"] == "warning"
            assert "PlainView" in diag["message"]
            assert "no projector" in diag["message"]
        finally:
            domain.close()
