from protean import Aggregate, Event, Projection, Projector
from protean.core.projector import on
from protean.fields import Identifier, String
from protean.server import Engine


class Return(Aggregate):
    reason = String()


class ReturnInAllOrders(Aggregate, stream_category="all_orders"):
    reason = String()


class ReturnRequested(Event, part_of=ReturnInAllOrders):
    return_id = Identifier(required=True)


class ReturnReport(Projection):
    return_id = Identifier(identifier=True)


received: list[str] = []


class ReturnReportProjectorForAllOrdersAndAll(
    Projector, projector_for=ReturnReport, stream_categories=["all_orders", "$all"]
):
    pass


class ReturnReportProjectorForBillingInvoice(
    Projector, projector_for=ReturnReport, stream_categories=["billing::invoice"]
):
    pass


class ReturnReportProjectorForReturn(
    Projector, projector_for=ReturnReport, aggregates=[Return]
):
    pass


class ReturnReportProjectorForAllOrders(
    Projector, projector_for=ReturnReport, stream_categories=["all_orders"]
):
    @on(ReturnRequested)
    def on_requested(self, event: ReturnRequested) -> None:
        received.append(event.return_id)


def test_a_bare_category_gets_the_domain_prefix(test_domain):
    test_domain.register(ReturnReport)
    test_domain.register(ReturnReportProjectorForAllOrdersAndAll)

    assert ReturnReportProjectorForAllOrdersAndAll.meta_.stream_categories == [
        "test::all_orders",
        "$all",
    ]


def test_a_qualified_category_stays_as_written(test_domain):
    test_domain.register(ReturnReport)
    test_domain.register(ReturnReportProjectorForBillingInvoice)

    assert ReturnReportProjectorForBillingInvoice.meta_.stream_categories == [
        "billing::invoice"
    ]


def test_a_category_derived_from_aggregates_is_not_prefixed_twice(test_domain):
    test_domain.register(Return)
    test_domain.register(ReturnReport)
    test_domain.register(ReturnReportProjectorForReturn)

    assert ReturnReportProjectorForReturn.meta_.stream_categories == ["test::return"]


def test_a_bare_category_reads_the_aggregate_with_that_category(test_domain):
    received.clear()
    test_domain.config["event_processing"] = "async"
    test_domain.register(ReturnInAllOrders)
    test_domain.register(ReturnRequested)
    test_domain.register(ReturnReport)
    test_domain.register(ReturnReportProjectorForAllOrders)
    test_domain.init(traverse=False)

    returned = ReturnInAllOrders(reason="damaged")
    returned.raise_(ReturnRequested(return_id=returned.id))
    test_domain.repository_for(ReturnInAllOrders).add(returned)

    Engine(domain=test_domain, test_mode=True).run()

    assert received == [returned.id]
