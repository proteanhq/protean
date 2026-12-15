import pytest

from protean import (
    Aggregate,
    DatabaseModel,
    Projection,
    Repository,
    Subscriber,
)
from protean.exceptions import ConfigurationError
from protean.fields import String


class Order(Aggregate):
    name = String()


class ReportingInvoice(Aggregate, database="reporting"):
    number = String()


class Invoice(Aggregate):
    number = String()


class InvoiceRepository(Repository, part_of=Invoice, database_type="memory"):
    pass


@pytest.mark.parametrize(
    "base, opts",
    [
        (Aggregate, {}),
        (Projection, {}),
        (Subscriber, {"stream": "payments"}),
    ],
    ids=["aggregate", "projection", "subscriber"],
)
def test_provider_option_names_database(base, opts):
    with pytest.raises(ConfigurationError) as exc:

        class Invoice(base, provider="default", **opts):
            pass

    assert (
        exc.value.args[0]
        == "Renamed option(s) on `Invoice`: `provider` is now `database`"
    )


@pytest.mark.parametrize(
    "base",
    [Repository, DatabaseModel],
    ids=["repository", "database_model"],
)
def test_database_option_names_database_type(base):
    with pytest.raises(ConfigurationError) as exc:

        class OrderStore(base, part_of=Order, database="postgresql"):
            pass

    assert (
        exc.value.args[0]
        == "Renamed option(s) on `OrderStore`: `database` is now `database_type`"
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
