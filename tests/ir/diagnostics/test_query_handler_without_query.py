from protean import (
    Aggregate,
    Domain,
    Event,
    Projection,
    Projector,
    Query,
    QueryHandler,
    handle,
)
from protean.fields import Identifier
from protean.fields.simple import String
from protean.ir.builder import IRBuilder
from protean.utils.mixins import read
from tests.ir.diagnostics._helpers import (
    _findings,
)


class OrderView(Projection):
    order_id = Identifier(identifier=True)


# A query handler needs only a projection and no ``@read`` method. With
# no ``Query`` declared, nothing can invoke its read path.
class OrderViewQueryHandler(QueryHandler, part_of=OrderView):
    pass


class GetOrder(Query, part_of=OrderView):
    order_id = Identifier(required=True)


class OrderViewQueryHandlerWithByOrder(QueryHandler, part_of=OrderView):
    @read(GetOrder)
    def by_order(self, query):
        pass


class Order(Aggregate):
    name = String(max_length=50)


class OrderPlaced(Event, part_of=Order):
    order_id = Identifier(identifier=True)


class OrderViewProjector(
    Projector,
    projector_for=OrderView,
    aggregates=[Order],
):
    @handle(OrderPlaced)
    def on_placed(self, event):
        pass


class TestQueryHandlerWithoutQuery:
    def test_query_handler_without_query_flagged(self):
        domain = Domain(name="QHNoQuery", root_path=".")
        try:
            domain.register(OrderView)

            domain.register(OrderViewQueryHandler)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            findings = _findings(ir, "QUERY_HANDLER_WITHOUT_QUERY")
            assert len(findings) > 0
            finding = findings[0]
            assert "OrderView" in finding["element"]
            assert finding["level"] == "warning"
        finally:
            domain.close()

    def test_query_handler_with_query_not_flagged(self):
        domain = Domain(name="QHWithQuery", root_path=".")
        try:
            domain.register(OrderView)

            domain.register(GetOrder)

            domain.register(OrderViewQueryHandlerWithByOrder)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert _findings(ir, "QUERY_HANDLER_WITHOUT_QUERY") == []
        finally:
            domain.close()

    def test_projection_without_query_handler_not_flagged(self):
        domain = Domain(name="QHNeither", root_path=".")
        try:
            domain.register(Order)

            domain.register(OrderPlaced)

            domain.register(OrderView)

            domain.register(OrderViewProjector)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert _findings(ir, "QUERY_HANDLER_WITHOUT_QUERY") == []
        finally:
            domain.close()
