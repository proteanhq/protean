import pytest

from protean import (
    Aggregate,
    DatabaseModel,
    Projection,
    Repository,
    Subscriber,
)
from protean.exceptions import ConfigurationError
from protean.fields import Identifier, String


class Order(Aggregate):
    name = String()


class OrderSummary(Projection):
    order_id = Identifier(identifier=True)


class PaymentSubscriber(Subscriber):
    def __call__(self, payload: dict) -> None:
        pass


class OrderRepository(Repository):
    pass


class OrderModel(DatabaseModel):
    pass


class ReportingInvoice(Aggregate, database="reporting"):
    number = String()


class Invoice(Aggregate):
    number = String()


class InvoiceRepository(Repository, part_of=Invoice, database_type="memory"):
    pass


@pytest.mark.parametrize(
    "element_cls, opts",
    [
        (Order, {}),
        (OrderSummary, {}),
        (PaymentSubscriber, {"stream": "payments"}),
    ],
    ids=["aggregate", "projection", "subscriber"],
)
def test_provider_option_names_database(test_domain, element_cls, opts):
    with pytest.raises(ConfigurationError) as exc:
        test_domain.register(element_cls, provider="default", **opts)

    assert exc.value.args[0] == "Renamed option(s): `provider` is now `database`"


@pytest.mark.parametrize(
    "element_cls",
    [OrderRepository, OrderModel],
    ids=["repository", "database_model"],
)
def test_database_option_names_database_type(test_domain, element_cls):
    test_domain.register(Order)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.register(element_cls, part_of=Order, database="postgresql")

    assert exc.value.args[0] == "Renamed option(s): `database` is now `database_type`"


def test_a_class_keyword_rejects_the_provider_option():
    with pytest.raises(ConfigurationError) as exc:

        class Invoice(Aggregate, provider="default"):
            number = String()

    assert (
        exc.value.args[0]
        == "Renamed option(s) on `Invoice`: `provider` is now `database`"
    )


def test_database_option_registers_on_an_aggregate(test_domain):
    test_domain.register(ReportingInvoice)

    assert ReportingInvoice.meta_.database == "reporting"


def test_database_type_option_registers_on_a_repository(test_domain):
    test_domain.register(Invoice)
    test_domain.register(InvoiceRepository)

    assert InvoiceRepository.meta_.database_type == "memory"


def test_an_unrelated_unknown_option_keeps_the_generic_error(test_domain):
    with pytest.raises(ConfigurationError) as exc:
        test_domain.register(Order, colour="red")

    assert exc.value.args[0] == "Unknown option(s) {'colour'}"
