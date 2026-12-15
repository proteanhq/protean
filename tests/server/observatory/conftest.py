from collections.abc import Sequence

import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from starlette.routing import BaseRoute

from protean.server.observatory import Observatory
from tests.shared import initialize_domain


def route_paths(routes: Sequence[BaseRoute]) -> list[str]:
    """Return the effective path of each route, including the routes of included sub-routers.

    ``include_router`` appends ``_IncludedRouter`` nodes that resolve prefixes lazily.
    FastAPI's public ``iter_route_contexts`` is the supported helper that lists the routes
    under those nodes.
    FastAPI builds the OpenAPI schema with the same helper.
    """
    return [
        route_context.path
        for route_context in iter_route_contexts(routes)
        if route_context.path is not None
    ]


@pytest.fixture(autouse=True)
def test_domain(request):
    if "no_test_domain" in request.keywords:
        yield
    else:
        domain = initialize_domain(name="Observatory Tests", root_path=__file__)
        domain.init(traverse=False)

        with domain.domain_context():
            yield domain
        domain.close()


@pytest.fixture
def multi_agg_domain():
    """Domain with several aggregates, for tests of the edges between aggregates."""
    from protean import Aggregate, Command, CommandHandler, Domain, Event, EventHandler
    from protean.fields import Identifier, String
    from protean.utils.mixins import handle

    domain = Domain(name="MultiAgg")

    class Order(Aggregate):
        customer_id = Identifier(required=True)
        status = String(default="draft")

        def place(self):
            self.raise_(OrderPlaced(order_id=self.id, customer_id=self.customer_id))

    domain.register(Order)

    class OrderPlaced(Event, part_of=Order):
        order_id = Identifier(required=True)
        customer_id = Identifier(required=True)

    domain.register(OrderPlaced)

    class PlaceOrder(Command, part_of=Order):
        order_id = Identifier(required=True)
        customer_id = Identifier(required=True)

    domain.register(PlaceOrder)

    class OrderCommandHandler(CommandHandler, part_of=Order):
        @handle(PlaceOrder)
        def handle_place_order(self, command):
            pass

    domain.register(OrderCommandHandler)

    class Inventory(Aggregate):
        sku = String(required=True)
        quantity = String(default="0")

    domain.register(Inventory)

    class InventoryOrderHandler(
        EventHandler,
        part_of=Inventory,
        stream_category="order",
    ):
        @handle(OrderPlaced)
        def on_order_placed(self, event):
            pass

    domain.register(InventoryOrderHandler)

    domain.init(traverse=False)
    return domain


@pytest.fixture
def observatory(test_domain):
    return Observatory(domains=[test_domain])


@pytest.fixture
def client(observatory):
    return TestClient(observatory.app)


@pytest.fixture
def multi_agg_observatory(multi_agg_domain):
    return Observatory(domains=[multi_agg_domain])


@pytest.fixture
def multi_agg_client(multi_agg_observatory):
    return TestClient(multi_agg_observatory.app)
