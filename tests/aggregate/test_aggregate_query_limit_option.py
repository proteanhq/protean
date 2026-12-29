import datetime

import pytest

from protean import Aggregate


class Order(Aggregate):
    ordered_on: datetime.date | None = None


class OrderWithLimit500(Aggregate, limit=500):
    ordered_on: datetime.date | None = None


class OrderWithLimitNone(Aggregate, limit=None):
    ordered_on: datetime.date | None = None


class OrderWithNegativeLimit(Aggregate, limit=-1):
    ordered_on: datetime.date | None = None


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)


def test_entity_query_limit_is_100_by_default(test_domain):
    test_domain.register(Order)

    assert Order.meta_.limit == 100


def test_entity_query_limit_can_be_explicitly_set_in_entity_config(test_domain):
    test_domain.register(OrderWithLimit500)

    assert OrderWithLimit500.meta_.limit == 500


def test_entity_query_limit_can_be_unlimited(test_domain):
    test_domain.register(OrderWithLimitNone)

    assert OrderWithLimitNone.meta_.limit is None


def test_entity_query_limit_is_unlimited_when_limit_is_set_to_negative_value(
    test_domain,
):
    test_domain.register(OrderWithNegativeLimit)

    assert OrderWithNegativeLimit.meta_.limit is None
