"""A subclass replaces an inherited entity invariant only with an ``@invariant`` method."""

import pytest

from protean import Aggregate, Entity
from protean.core.entity import invariant
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import field


class Order(Aggregate):
    pass


class PostOverrideOrder(Aggregate):
    lines: list["LineWithPostOverride"] = field(default_factory=list)


class PreOverrideOrder(Aggregate):
    lines: list["LineWithPreOverride"] = field(default_factory=list)


class PlainOrder(Aggregate):
    lines: list["LineWithoutOverride"] = field(default_factory=list)


class BaseLine(Entity):
    n: int | None = None

    @invariant.post
    def n_rule(self):
        if self.n is not None and self.n > 5:
            raise ValidationError({"n": ["base: n must be at most 5"]})


class LineWithPostOverride(BaseLine, part_of=PostOverrideOrder):
    @invariant.post
    def n_rule(self):
        if self.n is not None and self.n > 10:
            raise ValidationError({"n": ["child: n must be at most 10"]})


class LineWithPreOverride(BaseLine, part_of=PreOverrideOrder):
    @invariant.pre
    def n_rule(self):
        pass


class LineWithoutOverride(BaseLine, part_of=PlainOrder):
    pass


class Line(BaseLine, part_of=Order):
    def n_rule(self):
        pass


@pytest.fixture
def register_order(test_domain):
    test_domain.register(Order)


def test_post_override_replaces_the_base_invariant(test_domain):
    test_domain.register(PostOverrideOrder)
    test_domain.register(LineWithPostOverride)
    test_domain.init(traverse=False)

    LineWithPostOverride(n=1)
    assert (
        LineWithPostOverride._invariants["post"]["n_rule"]
        is vars(LineWithPostOverride)["n_rule"]
    )
    order = PostOverrideOrder(lines=[LineWithPostOverride(n=7)])
    assert order.lines[0].n == 7

    with pytest.raises(ValidationError) as exc:
        PostOverrideOrder(lines=[LineWithPostOverride(n=11)])
    assert exc.value.messages == {"n": ["child: n must be at most 10"]}


def test_pre_override_replaces_the_base_post_invariant(test_domain):
    test_domain.register(PreOverrideOrder)
    test_domain.register(LineWithPreOverride)
    test_domain.init(traverse=False)

    LineWithPreOverride(n=1)
    assert (
        LineWithPreOverride._invariants["pre"]["n_rule"]
        is vars(LineWithPreOverride)["n_rule"]
    )
    assert "n_rule" not in LineWithPreOverride._invariants["post"]
    order = PreOverrideOrder(lines=[LineWithPreOverride(n=7)])
    assert order.lines[0].n == 7


def test_subclass_without_override_keeps_the_base_invariant(test_domain):
    test_domain.register(PlainOrder)
    test_domain.register(LineWithoutOverride)
    test_domain.init(traverse=False)

    assert LineWithoutOverride._invariants["post"]["n_rule"] is vars(BaseLine)["n_rule"]
    with pytest.raises(ValidationError) as exc:
        PlainOrder(lines=[LineWithoutOverride(n=7)])
    assert exc.value.messages == {"n": ["base: n must be at most 5"]}


def test_plain_method_shadowing_an_invariant_raises(test_domain, register_order):
    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.register(Line)

    assert str(exc.value).startswith(
        "`Line.n_rule` shadows the invariant `n_rule` of `BaseLine`"
    )
