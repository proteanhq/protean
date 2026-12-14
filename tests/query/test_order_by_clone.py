"""A chained ``order_by()`` call returns a new queryset and leaves the one it was called on unchanged."""

import pytest

from protean.core.projection import BaseProjection
from protean.fields import Identifier, Integer


class Score(BaseProjection):
    key = Identifier(identifier=True)
    n = Integer()


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.register(Score)
    test_domain.init(traverse=False)


def test_a_chained_order_by_leaves_the_parent_sort_unchanged(test_domain):
    """A chained ``order_by()`` adds its keys to the new queryset only (#2599)."""
    q1 = test_domain.view_for(Score).query.order_by("n")
    q2 = q1.order_by("key")

    assert q1._order_by == ["n"]
    assert q2._order_by == ["n", "key"]


def test_two_chained_calls_on_one_parent_build_the_same_sort(test_domain):
    """Calling ``order_by()`` twice on one queryset gives two equal, separate sorts (#2599)."""
    q1 = test_domain.view_for(Score).query.order_by("n")
    q2 = q1.order_by("key")
    q3 = q1.order_by("key")

    assert q2._order_by == ["n", "key"]
    assert q3._order_by == ["n", "key"]
    assert q1._order_by == ["n"]
    assert q2._order_by is not q1._order_by
    assert q3._order_by is not q1._order_by
    assert q3._order_by is not q2._order_by
