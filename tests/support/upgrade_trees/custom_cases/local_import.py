from protean import Aggregate
from protean.fields import Custom


def test_amount():
    from decimal import Decimal

    class Invoice(Aggregate):
        x = Custom(Decimal)

    assert Invoice
