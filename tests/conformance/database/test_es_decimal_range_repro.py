from decimal import Decimal

import pytest

from protean import Aggregate


class Product(Aggregate):
    price: Decimal


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.register(Product)
    test_domain.init(traverse=False)


def test_repro(test_domain, db):
    repo = test_domain.repository_for(Product)
    for p in ("9.5", "10", "100"):
        repo.add(Product(price=Decimal(p)))
    q = repo._dao.query
    print(
        "gt 9.6:",
        sorted(str(p.price) for p in q.filter(price__gt=Decimal("9.6")).all().items),
    )
    print(
        "lt 20:",
        sorted(str(p.price) for p in q.filter(price__lt=Decimal(20)).all().items),
    )
    print("order_by -price:", [str(p.price) for p in q.order_by("-price").all().items])
