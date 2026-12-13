"""A chained ``order_by()`` call returns a new queryset and leaves the one it was called on unchanged."""

import pytest

from protean.core.projection import BaseProjection
from protean.fields import Identifier, Integer


class Score(BaseProjection):
    key = Identifier(identifier=True)
    n = Integer()
    group = Integer()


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
    assert q3._order_by is not q2._order_by


def test_the_parent_returns_rows_in_its_own_order(test_domain):
    """The parent queryset sorts its results by its own keys after a child is built (#2599)."""
    repo = test_domain.repository_for(Score)
    for key, (n, group) in enumerate([(2, 1), (1, 1), (3, 2)]):
        repo.add(Score(key=str(key), n=n, group=group))

    parent = test_domain.view_for(Score).query.order_by("-group")
    child = parent.order_by("n")

    parent_ns = [item.n for item in parent.all().items]
    child_ns = [item.n for item in child.all().items]

    # Sorted by `-group` then `n`, the parent would return [3, 1, 2].
    assert parent_ns == [3, 2, 1]
    assert child_ns == [3, 1, 2]
