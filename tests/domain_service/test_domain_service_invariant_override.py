"""A subclass replaces an inherited domain service invariant only with an ``@invariant`` method."""

import pytest

from protean import Aggregate, DomainService
from protean.core.entity import invariant
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.utils import clone_class


class Aggregate1(Aggregate):
    pass


class Aggregate2(Aggregate):
    pass


class BaseService(DomainService, part_of=[Aggregate1, Aggregate2]):
    @invariant.post
    def n_rule(self):
        pass

    def __call__(self):
        pass


class StrictService(DomainService, part_of=[Aggregate1, Aggregate2]):
    @invariant.post
    def n_rule(self):
        raise ValidationError({"n": ["base: rejected"]})

    def __call__(self):
        return "done"


class StrictServiceWithPostOverride(StrictService, part_of=[Aggregate1, Aggregate2]):
    @invariant.post
    def n_rule(self):
        pass


class ServiceWithNewInvariants(BaseService, part_of=[Aggregate1, Aggregate2]):
    @invariant.post
    def z_rule(self):
        pass

    @invariant.post
    def a_rule(self):
        pass


class ServiceWithPreOverride(BaseService, part_of=[Aggregate1, Aggregate2]):
    @invariant.pre
    def n_rule(self):
        pass


class Child(BaseService, part_of=[Aggregate1, Aggregate2]):
    def n_rule(self):
        pass


class ServiceWithPlainMethod(BaseService, part_of=[Aggregate1, Aggregate2]):
    def process(self):
        pass


class Shadow(StrictService):
    def n_rule(self):
        pass


@pytest.fixture(autouse=True)
def register_aggregates(test_domain):
    test_domain.register(Aggregate1)
    test_domain.register(Aggregate2)


def test_post_override_runs_in_place_of_the_base_invariant(test_domain):
    test_domain.register(StrictService)
    test_domain.register(StrictServiceWithPostOverride)

    assert StrictServiceWithPostOverride(Aggregate1(), Aggregate2())() == "done"
    with pytest.raises(ValidationError) as exc:
        StrictService(Aggregate1(), Aggregate2())()
    assert exc.value.messages == {"n": ["base: rejected"]}


def test_invariants_are_registered_in_name_order(test_domain):
    test_domain.register(ServiceWithNewInvariants)

    assert list(ServiceWithNewInvariants._invariants["post"]) == [
        "a_rule",
        "n_rule",
        "z_rule",
    ]


def test_pre_override_replaces_the_base_post_invariant(test_domain):
    test_domain.register(ServiceWithPreOverride)

    assert (
        ServiceWithPreOverride._invariants["pre"]["n_rule"]
        is vars(ServiceWithPreOverride)["n_rule"]
    )
    assert "n_rule" not in ServiceWithPreOverride._invariants["post"]


def test_plain_method_shadowing_an_invariant_raises(test_domain):
    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.register(Child)

    message = str(exc.value)
    assert "Child" in message
    assert "n_rule" in message
    assert "`BaseService`" in message


def test_subclass_of_a_registered_service_keeps_the_invariant(test_domain):
    test_domain.register(BaseService)
    test_domain.register(ServiceWithPlainMethod)

    assert set(ServiceWithPlainMethod._invariants["post"]) == {"n_rule"}


def test_plain_method_shadowing_a_registered_service_invariant_raises(test_domain):
    test_domain.register(BaseService)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.register(Child)

    assert "`BaseService`" in str(exc.value)


def test_clone_of_a_service_keeps_its_invariants(test_domain):
    # ``clone_class`` builds the copy in ``protean.utils``.
    clone = clone_class(StrictService, "StrictServiceCopy")
    test_domain._register_framework_element(clone, part_of=[Aggregate1, Aggregate2])

    assert set(clone._invariants["post"]) == {"n_rule"}
    with pytest.raises(ValidationError):
        clone(Aggregate1(), Aggregate2())()


def test_clone_with_a_plain_method_shadowing_an_invariant_raises(test_domain):
    clone = clone_class(Shadow, "ShadowCopy")

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain._register_framework_element(clone, part_of=[Aggregate1, Aggregate2])

    message = str(exc.value)
    assert "`ShadowCopy.n_rule`" in message
    assert "`StrictService`" in message
