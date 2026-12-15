"""A subclass replaces an inherited domain service invariant only with an ``@invariant`` method."""

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.domain_service import BaseDomainService
from protean.core.entity import invariant
from protean.exceptions import IncorrectUsageError


class Aggregate1(BaseAggregate):
    pass


class Aggregate2(BaseAggregate):
    pass


class BaseService(BaseDomainService):
    @invariant.post
    def n_rule(self):
        pass

    def __call__(self):
        pass


@pytest.fixture(autouse=True)
def register_aggregates(test_domain):
    test_domain.register(Aggregate1)
    test_domain.register(Aggregate2)


def test_pre_override_replaces_the_base_post_invariant(test_domain):
    class Child(BaseService):
        @invariant.pre
        def n_rule(self):
            pass

    test_domain.register(Child, part_of=[Aggregate1, Aggregate2])

    assert Child._invariants["pre"]["n_rule"] is vars(Child)["n_rule"]
    assert "n_rule" not in Child._invariants["post"]


def test_plain_method_shadowing_an_invariant_raises(test_domain):
    class Child(BaseService):
        def n_rule(self):
            pass

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.register(Child, part_of=[Aggregate1, Aggregate2])

    message = str(exc.value)
    assert "Child" in message
    assert "n_rule" in message
    assert "`BaseService`" in message


def test_subclass_of_a_registered_service_keeps_the_invariant(test_domain):
    test_domain.register(BaseService, part_of=[Aggregate1, Aggregate2])

    class Child(BaseService):
        def process(self):
            pass

    test_domain.register(Child, part_of=[Aggregate1, Aggregate2])

    assert set(Child._invariants["post"]) == {"n_rule"}


def test_plain_method_shadowing_a_registered_service_invariant_raises(test_domain):
    test_domain.register(BaseService, part_of=[Aggregate1, Aggregate2])

    class Child(BaseService):
        def n_rule(self):
            pass

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.register(Child, part_of=[Aggregate1, Aggregate2])

    assert "`BaseService`" in str(exc.value)
