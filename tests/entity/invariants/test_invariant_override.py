"""A subclass replaces an inherited entity invariant only with an ``@invariant`` method."""

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity, invariant
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import HasMany, Integer


class Order(BaseAggregate):
    lines = HasMany("Line")


class BaseLine(BaseEntity):
    n: Integer()

    @invariant.post
    def n_rule(self):
        if self.n is not None and self.n > 5:
            raise ValidationError({"n": ["base: n must be at most 5"]})


class Line(BaseLine):
    @invariant.post
    def n_rule(self):
        if self.n is not None and self.n > 10:
            raise ValidationError({"n": ["child: n must be at most 10"]})


@pytest.fixture
def register_order(test_domain):
    test_domain.register(Order)


def test_post_override_replaces_the_base_invariant(test_domain, register_order):
    test_domain.register(Line, part_of=Order)
    test_domain.init(traverse=False)

    Line(n=1)
    assert Line._invariants["post"]["n_rule"] is vars(Line)["n_rule"]
    assert Line(n=7).n == 7

    with pytest.raises(ValidationError) as exc:
        Line(n=11)
    assert exc.value.messages == {"n": ["child: n must be at most 10"]}


def test_pre_override_replaces_the_base_post_invariant(test_domain, register_order):
    class Line(BaseLine):
        @invariant.pre
        def n_rule(self):
            pass

    test_domain.register(Line, part_of=Order)
    test_domain.init(traverse=False)

    Line(n=1)
    assert Line._invariants["pre"]["n_rule"] is vars(Line)["n_rule"]
    assert "n_rule" not in Line._invariants["post"]
    assert Line(n=7).n == 7


def test_subclass_without_override_keeps_the_base_invariant(
    test_domain, register_order
):
    class Line(BaseLine):
        pass

    test_domain.register(Line, part_of=Order)
    test_domain.init(traverse=False)

    assert Line._invariants["post"]["n_rule"] is vars(BaseLine)["n_rule"]
    with pytest.raises(ValidationError) as exc:
        Line(n=7)
    assert exc.value.messages == {"n": ["base: n must be at most 5"]}


def test_plain_method_shadowing_an_invariant_raises(test_domain, register_order):
    class Line(BaseLine):
        def n_rule(self):
            pass

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.register(Line, part_of=Order)

    assert str(exc.value).startswith(
        "`Line.n_rule` shadows the invariant `n_rule` of `BaseLine`"
    )
