import pytest

from protean import Aggregate, Projection, Query, QueryHandler
from protean.exceptions import IncorrectUsageError
from protean.fields import Float, Identifier, String
from protean.utils.mixins import read


class OrderSummary(Projection):
    order_id = Identifier(identifier=True)
    customer_name = String(max_length=100)
    total_amount = Float()


class ProductCatalog(Projection):
    product_id = Identifier(identifier=True)
    name = String(max_length=200)


class GetOrdersByCustomer(Query):
    customer_id = Identifier(required=True)


class SearchProducts(Query, part_of=ProductCatalog):
    keyword = String(required=True)


class Order(Aggregate):
    order_id = Identifier(identifier=True)
    customer_name = String(max_length=100)


class TestPartOfValidation:
    def test_part_of_is_required(self, test_domain):
        with pytest.raises(
            IncorrectUsageError,
            match="needs to be associated with a Projection",
        ):
            test_domain.register(OrderSummary)

            class NoPartOfHandler(QueryHandler):
                @read(GetOrdersByCustomer)
                def get_by_customer(self, query):
                    return []

            test_domain.register(NoPartOfHandler)

    def test_part_of_must_be_a_projection(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer, part_of=OrderSummary)

        class WrongPartOfHandler(QueryHandler, part_of=Order):
            @read(GetOrdersByCustomer)
            def get_by_customer(self, query):
                return []

        with pytest.raises(
            IncorrectUsageError,
            match="can only be associated with a Projection; `Order` is an Aggregate",
        ):
            test_domain.register(WrongPartOfHandler)

    def test_string_part_of_resolves_to_projection(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer, part_of=OrderSummary)

        class StringPartOfHandler(QueryHandler, part_of="OrderSummary"):
            @read(GetOrdersByCustomer)
            def get_by_customer(self, query):
                return []

        test_domain.register(StringPartOfHandler)
        test_domain.init(traverse=False)

        assert StringPartOfHandler.meta_.part_of == OrderSummary


class TestQueryProjectionMismatch:
    def test_query_projection_must_match_handler_projection(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(ProductCatalog)
        test_domain.register(GetOrdersByCustomer, part_of=OrderSummary)
        test_domain.register(SearchProducts)

        class MismatchedHandler(QueryHandler, part_of=OrderSummary):
            # SearchProducts belongs to ProductCatalog. This handler belongs to OrderSummary.
            @read(SearchProducts)
            def search(self, query):
                return []

        test_domain.register(MismatchedHandler)

        with pytest.raises(
            IncorrectUsageError,
            match="is not associated with the same projection",
        ):
            test_domain.init(traverse=False)


class TestValidateDomainCatchesUnregisteredProjection:
    def test_query_handler_with_unregistered_projection(self, test_domain):
        from protean.utils import DomainObjects, fqn

        class GhostProjection(Projection):
            item_id = Identifier(identifier=True)
            name = String(max_length=100)

        # With no ``@read`` methods, the handler passes ``_setup_query_handlers``.
        class EmptyHandler(QueryHandler, part_of=GhostProjection):
            pass

        test_domain.register(GhostProjection)
        test_domain.register(EmptyHandler)

        del test_domain.registry._elements[DomainObjects.PROJECTION.value][
            fqn(GhostProjection)
        ]

        with pytest.raises(
            IncorrectUsageError,
            match="is not a Projection, or is not registered",
        ):
            test_domain.init(traverse=False)


class TestHandlerMethodValidation:
    def test_read_target_must_be_a_query(self, test_domain):
        test_domain.register(OrderSummary)

        class NotAQuery:
            pass

        class BadTargetHandler(QueryHandler, part_of=OrderSummary):
            @read(NotAQuery)
            def bad_method(self, query):
                return []

        test_domain.register(BadTargetHandler)

        with pytest.raises(
            IncorrectUsageError,
            match="is not associated with a query",
        ):
            test_domain.init(traverse=False)

    def test_query_must_have_part_of(self, test_domain):
        test_domain.register(OrderSummary)

        class OrphanQuery(Query, abstract=True):
            """Abstract query with no part_of."""

            value = String()

        # The factory raises for a query with no part_of unless it is abstract.
        test_domain.register(OrphanQuery)

        class BadHandler(QueryHandler, part_of=OrderSummary):
            @read(OrphanQuery)
            def handle(self, query):
                return []

        test_domain.register(BadHandler)

        with pytest.raises(
            IncorrectUsageError,
            match="is not associated with a projection",
        ):
            test_domain.init(traverse=False)
